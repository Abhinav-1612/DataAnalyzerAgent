import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'

export const repo = fileURLToPath(new URL('../../', import.meta.url))
const frontend = join(repo, 'frontend')
const backend = join(repo, 'backend')
const windows = process.platform === 'win32'

async function openPort() {
  const socket = createServer().listen(0, '127.0.0.1')
  await once(socket, 'listening')
  const port = socket.address().port
  await new Promise((resolve, reject) => socket.close((error) => error ? reject(error) : resolve()))
  return port
}

function spawnServer(name, file, args, cwd, env) {
  const child = spawn(file, args, { cwd, env: { ...process.env, ...env }, windowsHide: true })
  let output = ''
  child.on('error', (error) => { output += error.message })
  for (const stream of [child.stdout, child.stderr]) {
    stream.setEncoding('utf8')
    stream.on('data', (chunk) => { output = (output + chunk).slice(-5000) })
  }
  async function waitFor(url) {
    for (let attempt = 0; attempt < 250 && child.exitCode === null; attempt += 1) {
      try {
        if ((await fetch(url, { signal: AbortSignal.timeout(1000) })).ok) return
      } catch {
        // The service is still starting.
      }
      await delay(200)
    }
    throw new Error(name + ' did not start:\n' + output)
  }
  async function stop() {
    if (child.exitCode !== null || !child.pid) return
    if (windows) {
      const cleanup = spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true })
      await once(cleanup, 'exit')
    } else {
      child.kill('SIGTERM')
    }
  }
  return { child, waitFor, stop, output: () => output }
}

export async function testServer(t) {
  if (process.env.INSIGHTFORGE_TEST_URL) return process.env.INSIGHTFORGE_TEST_URL
  const directory = await mkdtemp(join(tmpdir(), 'insightforge-browser-'))
  const backendPort = await openPort()
  const frontendPort = await openPort()
  const origin = 'http://127.0.0.1:' + frontendPort
  const target = 'http://127.0.0.1:' + backendPort
  const virtualPython = join(backend, windows ? '.venv/Scripts/python.exe' : '.venv/bin/python')
  const python = process.env.TEST_PYTHON || (existsSync(virtualPython) ? virtualPython : windows ? 'python' : 'python3')
  const vite = join(frontend, 'node_modules', 'vite', 'bin', 'vite.js')
  const viteEnv = { VITE_API_BASE_URL: '/api', INSIGHTFORGE_DEV_API_TARGET: target }
  const build = spawnServer('Vite production build', process.execPath, [vite, 'build'], frontend, viteEnv)
  const [exitCode] = await once(build.child, 'exit')
  assert.equal(exitCode, 0, build.output())

  const api = spawnServer('FastAPI', python, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(backendPort)], backend, {
    DATABASE_URL: 'sqlite:///' + join(directory, 'test.db').replaceAll('\\', '/'),
    STORAGE_DIR: join(directory, 'storage'),
    FRONTEND_ORIGIN: origin,
    GROQ_API_KEY: '',
    AUTH_JWT_SECRET: randomBytes(32).toString('hex'),
    AUTH_COOKIE_SECURE: 'false',
    AUTH_ALLOW_REGISTRATION: 'true',
  })
  const preview = spawnServer('Vite preview', process.execPath, [vite, 'preview', '--host', '127.0.0.1', '--port', String(frontendPort), '--strictPort'], frontend, viteEnv)
  t.after(async () => {
    await Promise.all([api.stop(), preview.stop()])
    await rm(directory, { recursive: true, force: true, maxRetries: 5 }).catch((error) => t.diagnostic(error.message))
  })
  await Promise.all([api.waitFor(target + '/api/ready'), preview.waitFor(origin)])
  return origin
}
