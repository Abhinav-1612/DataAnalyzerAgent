import { useEffect, useRef } from 'react'

export default function Waves({ compact = false }) {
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
      const t = motion.matches ? 0 : time/(compact ? 3400 : 2300)
      const layers = compact ? 17 : 42
      for (let layer=0; layer<layers; layer++) {
        const z = layer/(layers-1)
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
      if (time-last>(compact ? 45 : 32)) { draw(time); last=time }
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
  },[compact])
  return <canvas className={compact ? "workspace-waves" : "forge-waves"} ref={canvas} aria-hidden="true" />
}
