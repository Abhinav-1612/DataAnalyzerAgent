import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useSession } from '../context/session'
import AuthPage from './AuthPage'
import { ArrowDown, ArrowRight, ChartSpline, FileSpreadsheet, ScanSearch, SlidersHorizontal, FileDown } from 'lucide-react'
import Waves from '../components/Waves'
import Wordmark from '../components/Wordmark'
import '../styles/landing.css'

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
      <a className="forge-logo" href="#top"><img className="brand-mark" width="36" height="36" src="/insightforge.svg" alt="" /><Wordmark /></a>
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
          <h1>Read between<br/><em>the rows.</em></h1>
          <p>Drop in a spreadsheet to see your first charts. Spot missing data, compare trends and ask questions in plain English.</p>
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
