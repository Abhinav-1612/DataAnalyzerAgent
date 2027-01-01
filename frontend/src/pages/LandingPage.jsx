import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useSession } from '../context/session'
import AuthPage from './AuthPage'
import { ArrowDown, ArrowRight, ChartNoAxesCombined, ChartSpline, FileSpreadsheet, ScanSearch, SlidersHorizontal, FileDown } from 'lucide-react'
import '../styles/landing.css'

function Waves() {
  const canvas = useRef(null)
  useEffect(() => {
    const node = canvas.current
    const ctx = node.getContext('2d')
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame, visible = false, last = -100
    function draw(time) {
      const w = node.clientWidth
      const h = node.clientHeight
      const scale = Math.min(window.devicePixelRatio, 2)
      if (node.width !== Math.round(w*scale) || node.height !== Math.round(h*scale)) {
        node.width = Math.round(w*scale)
        node.height = Math.round(h*scale)
      }
      ctx.setTransform(scale,0,0,scale,0,0)
      ctx.clearRect(0,0,w,h)
      const t = motion.matches ? 0 : time/2300
      for (let layer=0; layer<42; layer++) {
        const z = layer/41
        const height = x => h*(.65 + z*.32 - .35*Math.pow(2*x-1,2)
          + .13*Math.sin(11*x+z*4+t) + .06*Math.cos(21*x-z*3-t*.7))
        ctx.beginPath()
        for (let i=0; i<=240; i++) ctx.lineTo(w*i/240,height(i/240))
        ctx.strokeStyle = 'rgba(34,103,243,' + (.12+z*.43) + ')'
        ctx.stroke()
        if (layer%8 === 0) {
          ctx.lineTo(w,h)
          ctx.lineTo(0,h)
          ctx.fillStyle = 'rgba(70,135,255,.06)'
          ctx.fill()
        }
        if (layer%10 === 0) {
          for (let j=0;j<5;j++) {
            const x = (j+.5+.31*Math.sin(t+layer+j))/5
            ctx.beginPath()
            ctx.arc(x*w,height(x),3,0,Math.PI*2)
            ctx.fillStyle = '#2264eb'
            ctx.fill()
          }
        }
      }
    }
    function animate(time) {
      if (time-last>32) { draw(time); last=time }
      frame=requestAnimationFrame(animate)
    }
    function restart() {
      cancelAnimationFrame(frame)
      draw(0)
      if (visible && !motion.matches) frame=requestAnimationFrame(animate)
    }
    const observer = new IntersectionObserver(([entry]) => { visible=entry.isIntersecting; restart() })
    observer.observe(node)
    const resize = new ResizeObserver(restart)
    resize.observe(node)
    motion.addEventListener('change',restart)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      resize.disconnect()
      motion.removeEventListener('change',restart)
    }
  },[])
  return <canvas className="forge-waves" ref={canvas} aria-hidden="true" />
}

const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
const sample = {
  Revenue: [12,17,15,22,26,19,29,33,27,38,46,42].map(n => n*1000),
  Orders: [142,195,182,225,266,219,308,342,315,390,416,461],
}

function Demo() {
  const [metric,setMetric] = useState('Revenue')
  const [active,setActive] = useState(null)
  const values = sample[metric]
  const peak = Math.max(...values)
  const index = active ?? values.indexOf(peak)
  const format = value => (metric === 'Revenue' ? '$' : '') + value.toLocaleString('en-US')
  return <div className="forge-demo">
    <div className="forge-row"><span><FileSpreadsheet size={18}/> Sample sales · 2025</span>
      <div className="forge-switch">{Object.keys(sample).map(name =>
        <button key={name} aria-pressed={name===metric} onClick={() => {setMetric(name);setActive(null)}}>{name}</button>)}</div>
    </div>
    <p aria-live="polite">{months[index]} {metric.toLowerCase()} <strong>{format(values[index])}</strong></p>
    <div className="forge-bars">{values.map((value,i) =>
      <button key={months[i]} aria-label={months[i]+' '+metric+' '+format(value)} className={i===index?'current':''}
        onClick={() => setActive(i)} onPointerEnter={() => setActive(i)} onFocus={() => setActive(i)}>
        <i style={{height:80*value/peak+'%',animationDelay:i*45+'ms'}}/><span>{months[i]}</span>
      </button>)}</div>
    <div className="forge-finding"><ChartSpline size={22}/> {metric} peaked in {months[values.indexOf(peak)]} at {format(peak)}.</div>
  </div>
}

const steps = [
  [ScanSearch,'Check the source','Inspect column types, missing cells and duplicate rows. Preview cleaning changes before you approve them.'],
  [SlidersHorizontal,'Explore the patterns','Compare groups, change the time period or filter a chart. Save the view with its dataset version.'],
  [FileDown,'Share the evidence','Download the chart, export the numbers or open a report with the calculation and its limitations.'],
]

export default function LandingPage() {
  const { account } = useSession()
  const [mode, setMode] = useState(null)
  const start = label => account
    ? <Link className="forge-cta" to="/">Open dashboard <ArrowRight size={19}/></Link>
    : <button className="forge-cta" aria-haspopup="dialog" onClick={() => setMode('register')}>{label} <ArrowRight size={19}/></button>
  const root = useRef(null)
  useEffect(() => {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        entry.target.classList.add('entered')
        observer.unobserve(entry.target)
      }
    },{rootMargin:'0px 0px -5% 0px'})
    root.current.querySelectorAll('.forge-reveal').forEach(el => observer.observe(el))
    return () => observer.disconnect()
  },[])
  return <><div className="forge" ref={root} id="top">
    <header><nav aria-label="Main">
      <a className="forge-logo" href="#top"><ChartNoAxesCombined size={29} strokeWidth={2.6}/> InsightForge <b>AI</b></a>
      <div className="forge-nav"><a href="#explore">Interactive demo</a><a href="#workflow">How it works</a><a href="#questions">FAQ</a></div>
      {account ? <Link className="forge-login" to="/">Open dashboard <ArrowRight size={17}/></Link>
        : <div className="forge-access">
          <button aria-haspopup="dialog" onClick={() => setMode('login')}>Sign in</button>
          <button className="forge-login" aria-haspopup="dialog" onClick={() => setMode('register')}>Sign up</button>
        </div>}
    </nav></header>
    <main>
      <section className="forge-intro">
        <Waves/>
        <div className="forge-lead">
          <h1>See the story<br/>in <em>your data.</em></h1>
          <p>Upload a CSV or Excel file. InsightForge builds a chart gallery, flags data quality issues and helps you investigate the patterns.</p>
          <div className="forge-actions">{start('Create an account')}
            <a href="#explore">Try the demo <ArrowDown size={17}/></a></div>
        </div>
      </section>
      <section id="explore" className="forge-split forge-reveal">
        <div><span className="forge-label">Interactive demo</span>
          <h2>Which month came out on top?</h2>
          <p>Switch between revenue and orders in this sample. Select a bar to see the exact figure. The busiest month can tell a different story from the highest sales total.</p>
        </div>
        <Demo/>
      </section>
      <section id="workflow" className="forge-reveal">
        <span className="forge-label">How it works</span>
        <h2>From spreadsheet to report.</h2>
        <div className="forge-steps">{steps.map(([Icon,title,copy]) => <article key={title}>
          <Icon size={30}/><h3>{title}</h3><p>{copy}</p>
        </article>)}</div>
      </section>
      <section className="forge-split forge-reveal">
        <div className="forge-example"><span>Sample analysis</span><blockquote>How much revenue did we earn in the last quarter?</blockquote>
          <strong>${sample.Revenue.slice(-3).reduce((a,b)=>a+b,0).toLocaleString('en-US')}</strong>
          <p>Oct + Nov + Dec · Sample sales, 2025</p></div>
        <div><span className="forge-label">Ask your data</span>
          <h2>Follow a chart with a question.</h2>
          <p>Ask in plain English. Inspect the calculation, filters and supporting results, then ask a follow-up in the same conversation.</p></div>
      </section>
      <section id="questions" className="forge-reveal">
        <h2>Common questions</h2>
        <details><summary>Which files can I upload?</summary><p>Use a CSV or XLSX spreadsheet with column headers. The upload panel shows the file size limit for your workspace.</p></details>
        <details><summary>Can I explore my data without using AI?</summary><p>Yes. Profiling, cleaning previews and the automatic gallery run through the analytics engine. Some complex chat requests use AI to plan calculations.</p></details>
        <details><summary>What happens when I clean my data?</summary><p>After you approve a preview, InsightForge saves a new version. You can return to the original and reopen saved charts from earlier versions.</p></details>
      </section>
      <footer><h2>Bring your own data.</h2>{start('Get started')}{!account && <button aria-haspopup="dialog" onClick={() => setMode('login')}>Sign in</button>}</footer>
    </main>
  </div>
  {mode && <AuthPage key={mode} registration={mode === 'register'} onModeChange={setMode} />}
  </>
}
