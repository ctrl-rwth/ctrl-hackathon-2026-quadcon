import { useEffect, useRef, useState } from 'react'
import { Compass, LocateFixed, MapPin, Minus, Plus, ScanLine } from 'lucide-react'
import { apiUrl } from './api'
import { statusClass, statusIcon, statusText, type MapMeta, type Pose, type Snapshot } from './model'

export function asset(path?: string) {
  if (path?.startsWith('/demo/')) return path
  if (path?.startsWith('/api/')) return apiUrl(path)
  return undefined
}

export function SiteMap({ state, map, select }: {
  state: Snapshot; map: MapMeta | null; select: (id: string) => void
}) {
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [paperWidth, setPaperWidth] = useState(0)
  const drag = useRef<{ x: number; y: number; startX: number; startY: number } | null>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const paper = useRef<HTMLDivElement>(null)
  const track = state.patrol?.track ?? state.lastCompletedPatrol?.track
  const planned = state.robot.plannedPath

  useEffect(() => {
    if (!paper.current) return
    const observer = new ResizeObserver(([entry]) => setPaperWidth(entry.contentRect.width))
    observer.observe(paper.current)
    return () => observer.disconnect()
  }, [map])

  const project = (pose: Pose) => {
    if (!map) return [0, 0]
    const [x, y, yaw] = map.origin
    const dx = pose.x - x, dy = pose.y - y
    return [
      (Math.cos(yaw) * dx + Math.sin(yaw) * dy) / map.resolution,
      map.height - (-Math.sin(yaw) * dx + Math.cos(yaw) * dy) / map.resolution,
    ]
  }

  useEffect(() => {
    if (!map || !canvas.current) return
    const context = canvas.current.getContext('2d')
    if (!context) return
    context.clearRect(0, 0, map.width, map.height)
    context.lineWidth = Math.max(1, map.width / 180)
    context.lineJoin = 'round'
    for (const [points, color, dash] of [[planned, '#818cf8', [4, 4]], [track, '#4f46e5', []]] as const) {
      if (!points?.length) continue
      context.beginPath()
      context.setLineDash([...dash])
      context.strokeStyle = color
      for (const [index, point] of points.entries()) {
        const [x, y] = project(point)
        if (index === 0) context.moveTo(x, y)
        else context.lineTo(x, y)
      }
      context.stroke()
    }
  }, [map, track, planned])

  const located = state.ladders.filter(ladder => ladder.pose)
  const pixelsPerMetre = map ? paperWidth * zoom / (map.resolution * map.width) : 0
  const scaleMetres = [10, 5, 2, 1, .5, .2, .1].find(m => m * pixelsPerMetre <= 90) ?? .1
  const marker = (pose: Pose) => {
    const [x, y] = project(pose)
    return { left: `${100 * x / (map?.width ?? 1)}%`, top: `${100 * y / (map?.height ?? 1)}%` }
  }

  return <section className="panel map-panel">
    <header className="panel-header">
      <div className="panel-title"><span className="panel-icon"><MapPin size={19} /></span><div><h2>Baustellenkarte</h2><p>{state.location}</p></div></div>
      <span className="map-count"><i /> {located.length} Positionen</span>
    </header>
    <div className="map-window"
      onPointerDown={event => {
        if ((event.target as HTMLElement).closest('button') || !map || event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        drag.current = { x: pan.x, y: pan.y, startX: event.clientX, startY: event.clientY }
      }}
      onPointerMove={event => {
        if (!drag.current) return
        setPan({ x: drag.current.x + event.clientX - drag.current.startX, y: drag.current.y + event.clientY - drag.current.startY })
      }}
      onPointerUp={() => { drag.current = null }}
      onLostPointerCapture={() => { drag.current = null }}>
      {!map && <p className="map-empty">Keine Karte verfügbar</p>}
      {map && <div className="map-position" style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}>
        <div className="map-paper" ref={paper} style={{ aspectRatio: map.width / map.height, width: `min(100%, ${270 * map.width / map.height}px)` }}>
          <img className={map.source === 'simulated' ? 'map-raster sim' : 'map-raster'} src={asset(map.imageUrl)} draggable={false} alt="Grundriss der Baustelle" />
          <canvas ref={canvas} width={map.width} height={map.height} aria-hidden="true" />
          {located.map(ladder => <button key={ladder.ladderId} className={`pin ${statusClass[ladder.status]}`}
            style={marker(ladder.pose!)} onClick={() => select(ladder.ladderId)}
            title={`${ladder.ladderId} · ${statusText[ladder.status]}`}
            aria-label={`Leiter ${ladder.ladderId}, ${statusText[ladder.status]}`}>
            {statusIcon[ladder.status]}
          </button>)}
          {state.robot.pose && <span className="robot-marker" style={marker(state.robot.pose)} title="Roboter">
            <LocateFixed size={16} /></span>}
        </div>
      </div>}
      {map && <>
        <div className="north"><Compass size={16} style={{ transform: `rotate(${-map.origin[2]}rad)` }} /> N</div>
        <div className="map-tools">
          <button aria-label="Karte vergrößern" onClick={() => setZoom(value => Math.min(3, value + .25))}><Plus size={17} /></button>
          <button aria-label="Karte verkleinern" onClick={() => setZoom(value => Math.max(.75, value - .25))}><Minus size={17} /></button>
          <button aria-label="Karte zurücksetzen" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }) }}><ScanLine size={16} /></button>
        </div>
        {pixelsPerMetre > 0 && <div className="map-scale"><span>{scaleMetres.toLocaleString('de-DE')} m</span><i style={{ width: scaleMetres * pixelsPerMetre }} /></div>}
      </>}
    </div>
    <div className="map-legend">
      {(['OK', 'PLEASE_CHECK', 'NOT_OK', 'NOT_INSPECTED'] as const).map(status =>
        <span key={status}><i className={statusClass[status]}>{statusIcon[status]}</i>{statusText[status]}</span>)}
      <span><i className="indigo"><LocateFixed size={12} /></i>Roboter</span>
    </div>
  </section>
}
