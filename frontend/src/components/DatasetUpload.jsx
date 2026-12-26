import { useEffect, useRef, useState } from 'react'
import { CloudUpload, FileSpreadsheet, LoaderCircle, X } from 'lucide-react'
import { getUploadPolicy, isCancelled, uploadDataset } from '../services/api'
import { useWorkspace } from '../context/workspace'
import useResource from '../hooks/useResource'
import { bytes } from '../utils/format'
import { ErrorState } from './UI'

export default function DatasetUpload({ onUploaded, compact = false }) {
  const { datasets } = useWorkspace()
  const policy = useResource(getUploadPolicy)
  const input = useRef(null)
  const request = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [progress, setProgress] = useState(null)
  const [fileName, setFileName] = useState('')
  const [error, setError] = useState(null)
  useEffect(() => () => request.current?.abort(), [])

  async function submit(files) {
    if (!files?.length || request.current) return
    const file = files[0]
    setError(null)
    const extensions = policy.data?.extensions || ['.csv', '.xlsx']
    if (files.length !== 1) { setError('Choose one dataset at a time.'); return }
    if (!extensions.some((extension) => file.name.toLowerCase().endsWith(extension))) {
      setError('Choose a CSV or XLSX file.'); return
    }
    if (file.size === 0) { setError('This file is empty.'); return }
    if (policy.data && file.size > policy.data.max_size_bytes) {
      setError('This file exceeds the ' + bytes(policy.data.max_size_bytes) + ' upload limit.'); return
    }
    const controller = new AbortController()
    request.current = controller
    setFileName(file.name)
    setProgress(0)
    try {
      const result = await uploadDataset(file, (event) => {
        if (!controller.signal.aborted && event.total) setProgress(Math.round(event.loaded * 100 / event.total))
      }, controller.signal)
      if (!controller.signal.aborted) {
        datasets.reload()
        onUploaded(result)
      }
    } catch (failure) {
      if (!controller.signal.aborted && !isCancelled(failure)) setError(failure)
    } finally {
      if (!controller.signal.aborted) setProgress(null)
      if (request.current === controller) request.current = null
    }
  }

  function cancel() {
    request.current?.abort()
    request.current = null
    setProgress(null)
  }

  return <div className={'upload-component ' + (compact ? 'compact-upload' : '')}>
    <input ref={input} className="sr-only" tabIndex={-1} type="file" accept=".csv,.xlsx" aria-label="Dataset file"
      onChange={(event) => { submit(event.target.files); event.target.value = '' }} />
    {progress !== null ? <div className="upload-progress" role="status">
      <span className="upload-icon">{progress >= 100 ? <LoaderCircle className="animate-spin" size={23} /> : <FileSpreadsheet size={23} />}</span>
      <div className="progress-content"><strong>{progress >= 100 ? 'Profiling dataset…' : 'Uploading dataset…'}</strong>
        <small>{fileName}</small>
        {progress < 100 && <progress aria-label="Upload progress" max="100" value={progress} />}
      </div>
      <button onClick={cancel} type="button" className="icon-button" aria-label="Cancel upload"><X size={18} /></button>
    </div> : <div className={'dropzone ' + (dragging ? 'dragging' : '')}
      onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
      onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false) }}
      onDrop={(event) => { event.preventDefault(); setDragging(false); submit(event.dataTransfer.files) }}>
      <span className="upload-icon"><CloudUpload size={23} /></span>
      <strong>Drop your dataset here</strong>
      <p>CSV or XLSX{policy.data ? ' · Up to ' + bytes(policy.data.max_size_bytes) : ''}</p>
      <button type="button" className="button secondary small" onClick={() => input.current?.click()}>Browse files</button>
    </div>}
    {error && <ErrorState error={error} />}
  </div>
}
