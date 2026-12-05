import type { Point } from './types'

const W = 420
const H = 220
const PAD = { l: 48, r: 16, t: 14, b: 34 }

/** Log-log plot of running time against input size, with O(n) and O(n²) guides. */
export default function GrowthChart({ points }: { points: Point[] }) {
  const pts = points.filter((p) => p.ms > 0)
  if (pts.length < 2) return null

  const lx = (n: number) => Math.log10(n)
  const ly = (ms: number) => Math.log10(ms)
  const x0 = lx(pts[0].n)
  const x1 = lx(pts[pts.length - 1].n)
  const ys = pts.map((p) => ly(p.ms))
  // guides are anchored at the last point, where timing is most reliable
  const anchor = pts[pts.length - 1]
  // scale to the measurements; guides are clipped to this range
  const yMin = Math.min(...ys) - 0.3
  const yMax = Math.max(...ys) + 0.3
  const sx = (v: number) => PAD.l + ((v - x0) / (x1 - x0 || 1)) * (W - PAD.l - PAD.r)
  const sy = (v: number) => H - PAD.b - ((v - yMin) / (yMax - yMin || 1)) * (H - PAD.t - PAD.b)

  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${sx(lx(p.n)).toFixed(1)},${sy(ly(p.ms)).toFixed(1)}`).join(' ')
  // Draw each guide leftwards from the anchor until it leaves the plot, keeping its true slope.
  const guidePath = (k: number) => {
    const xStart = Math.max(x0, lx(anchor.n) - (ly(anchor.ms) - yMin) / k)
    const yStart = ly(anchor.ms) - k * (lx(anchor.n) - xStart)
    return `M${sx(xStart)},${sy(yStart)} L${sx(lx(anchor.n))},${sy(ly(anchor.ms))}`
  }

  const xTicks = pts.filter((_, i) => i % Math.ceil(pts.length / 5) === 0 || i === pts.length - 1)
  const yTickVals: number[] = []
  for (let e = Math.ceil(yMin); e <= Math.floor(yMax); e++) yTickVals.push(e)

  return (
    <figure className="growth">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Running time against input size, log scale">
        {yTickVals.map((e) => (
          <g key={e}>
            <line x1={PAD.l} x2={W - PAD.r} y1={sy(e)} y2={sy(e)} className="gridline" />
            <text x={PAD.l - 6} y={sy(e) + 4} textAnchor="end" className="tick">{fmtMs(10 ** e)}</text>
          </g>
        ))}
        {xTicks.map((p) => (
          <text key={p.n} x={sx(lx(p.n))} y={H - PAD.b + 16} textAnchor="middle" className="tick">{fmtN(p.n)}</text>
        ))}
        <text x={(W + PAD.l) / 2} y={H - 4} textAnchor="middle" className="axis">input size n (log scale)</text>
        <path d={guidePath(2)} className="guide quad" />
        <path d={guidePath(1)} className="guide lin" />
        <path d={line} className="measured" />
        {pts.map((p) => (
          <circle key={p.n} cx={sx(lx(p.n))} cy={sy(ly(p.ms))} r={3.2} className="dot">
            <title>{`n = ${p.n.toLocaleString()}: ${p.ms.toFixed(2)} ms`}</title>
          </circle>
        ))}
      </svg>
      <figcaption>
        <span className="key measured-key">your code</span>
        <span className="key lin-key">O(n) slope</span>
        <span className="key quad-key">O(n²) slope</span>
      </figcaption>
    </figure>
  )
}

function fmtN(n: number) {
  if (n >= 1e6) return `${+(n / 1e6).toFixed(1)}M`
  if (n >= 1e3) return `${+(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k`
  return String(n)
}

function fmtMs(ms: number) {
  if (ms >= 1000) return `${+(ms / 1000).toFixed(1)}s`
  if (ms >= 1) return `${+ms.toFixed(0)}ms`
  if (ms >= 0.001) return `${+(ms * 1000).toFixed(0)}µs`
  return `${+(ms * 1e6).toFixed(0)}ns`
}
