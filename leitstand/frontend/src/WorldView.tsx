import { lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Crosshair, Download, Footprints, Gamepad2,
  List, Map as MapIcon, Maximize, Minimize, Play, RotateCcw, SlidersHorizontal, X,
} from 'lucide-react'
import type { CameraMode } from './Scene3D'
import { outcome, useDrive, useMapCatalog, useMujoco, zone, type DriveKey, type MapEntry, type SimInspection, type SimLadder, type SimPose, type SimRun } from './mujoco'
import './world3d.css'

const Scene3D = lazy(() => import('./Scene3D'))
const cameraModes = [
  { value: 'orbit', label: 'Übersicht', icon: MapIcon },
  { value: 'robot', label: 'B2 folgen', icon: Crosshair },
  { value: 'walk', label: 'Gehen', icon: Footprints },
] as const
const movement = [
  { key: 'forward', walk: 'KeyW', icon: ArrowUp, label: 'Vorwärts' },
  { key: 'left', walk: 'KeyA', icon: ArrowLeft, label: 'Links' },
  { key: 'back', walk: 'KeyS', icon: ArrowDown, label: 'Rückwärts' },
  { key: 'right', walk: 'KeyD', icon: ArrowRight, label: 'Rechts' },
] as const
const format = (value: number, decimals = 1) => value.toLocaleString('de-DE', {
  minimumFractionDigits: decimals, maximumFractionDigits: decimals,
})
const selectedMap = () => new URLSearchParams(location.search).get('karte') ?? 'default'
const types: Record<string, string> = {
  leaning: 'Anlegeleiter', step: 'Stehleiter', extension: 'Schiebeleiter', sectional: 'Steckleiter',
  multipurpose: 'Mehrzweckleiter', platform: 'Podestleiter', stool: 'Tritt',
}
const ladderType = (ladder: SimLadder) => types[ladder.kind] ?? types[ladder.ladder_type]

export function WorldView() {
  const { entries, error } = useMapCatalog()
  const [mapId, setMapId] = useState(selectedMap)
  const pickerElement = useRef<HTMLSelectElement>(null)
  const entry = entries.find(item => item.id === mapId) ?? entries[0]

  useEffect(() => {
    const onBack = () => setMapId(selectedMap())
    window.addEventListener('popstate', onBack)
    return () => window.removeEventListener('popstate', onBack)
  }, [])

  if (!entry) return <div className="map-loading" role="status">{error || 'Karten werden geladen …'}</div>

  function switchMap(id: string) {
    const url = new URL(location.href)
    if (id === 'default') url.searchParams.delete('karte')
    else url.searchParams.set('karte', id)
    history.pushState(null, '', url)
    setMapId(id)
    requestAnimationFrame(() => pickerElement.current?.focus())
  }

  return <MapWorkspace key={entry.id} entry={entry} picker={
    <label className="map-picker"><span>Karte</span>
      <select ref={pickerElement} value={entry.id} onChange={event => switchMap(event.target.value)}>
        {entries.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </label>}/>
}

function MapWorkspace({ entry, picker }: { entry: MapEntry; picker: ReactNode }) {
  const { site, pose, siteError, mismatch, local } = useMujoco(entry)
  const [mode, setMode] = useState<CameraMode>('orbit')
  const [reset, setReset] = useState(0)
  const [walls, setWalls] = useState(17)
  const [selected, setSelected] = useState<string | null>(null)
  const [sidePanel, setSidePanel] = useState<'ladders' | 'tools' | null>(null)
  const [armed, setArmed] = useState(false)
  const [step, setStep] = useState<string | null>(null)
  const [trace, setTrace] = useState<SimPose[] | null>(null)
  const [run, setRun] = useState<SimRun | null>(null)
  const [progress, setProgress] = useState(-1)
  const [completed, setCompleted] = useState(false)
  const [replay, setReplay] = useState(false)
  const [reading, setReading] = useState(false)
  const [replayError, setReplayError] = useState('')
  const [fullscreen, setFullscreen] = useState(false)
  const panel = useRef<HTMLElement>(null)
  const replayRequest = useRef<AbortController | null>(null)
  const { error, hold } = useDrive(!!pose && armed && !replay, entry.id)
  const chosen = site?.ladders.find(ladder => ladder.ladder_id === selected)
  const connected = !!pose
  const inspections = useMemo(() => new Map<string, SimInspection>(run?.inspections.filter(inspection => completed || inspection.t <= progress)
    .map(inspection => [inspection.ladderId, inspection])), [run, progress, completed])
  const chosenInspection = chosen ? inspections.get(chosen.ladder_id) : undefined

  useEffect(() => {
    const changed = () => setFullscreen(document.fullscreenElement === panel.current)
    document.addEventListener('fullscreenchange', changed)
    return () => {
      if (document.fullscreenElement === panel.current) void document.exitFullscreen().catch(() => {})
      document.removeEventListener('fullscreenchange', changed)
      replayRequest.current?.abort()
    }
  }, [])
  useEffect(() => { if (!connected) setArmed(false) }, [connected])

  const changeCamera = (next: CameraMode) => {
    if (next === 'walk') setArmed(false)
    setStep(null)
    setMode(next)
    setReset(value => value + 1)
  }
  const setPanel = (next: 'ladders' | 'tools' | null) => {
    setSidePanel(next)
    if (next === 'ladders') setArmed(false)
  }
  const choose = (id: string) => {
    setPanel('ladders')
    setSelected(id)
    changeCamera('ladder')
  }
  const finishReplay = () => { setReplay(false); setCompleted(true) }
  const startReplay = async () => {
    if (!site || replay || reading) return
    setArmed(false)
    if (!trace || !run) {
      const cancel = new AbortController()
      replayRequest.current = cancel
      setReading(true)
      setReplayError('')
      try {
        const [routeResponse, runResponse] = await Promise.all([entry.replayUrl, entry.runUrl]
          .map(url => fetch(url, { signal: cancel.signal })))
        if (!routeResponse.ok || !runResponse.ok) throw new Error('Replay unavailable')
        const [samples, data] = await Promise.all([routeResponse.json() as Promise<SimPose[]>, runResponse.json() as Promise<SimRun>])
        if (cancel.signal.aborted) return
        const ladderIds = new Set(site.ladders.map(ladder => ladder.ladder_id))
        if (!Array.isArray(samples) || !samples.length || data.simulated !== true || data.siteKey !== site.siteKey ||
            !Array.isArray(data.inspections) || data.inspections.some(inspection => !ladderIds.has(inspection.ladderId) ||
              !Number.isFinite(inspection.t) || inspection.t < samples[0].t || inspection.t > samples[samples.length - 1].t)) {
          throw new Error('Incompatible replay and map')
        }
        setTrace(samples)
        setRun(data)
      } catch {
        if (cancel.signal.aborted) return
        setReplayError('Der Rundgang konnte nicht geladen werden.')
        setReading(false)
        return
      }
      setReading(false)
    }
    setProgress(-1)
    setCompleted(false)
    setReplay(true)
  }
  const press = (direction: DriveKey, walk: string, down: boolean) => {
    if (armed) hold(direction, down)
    else setStep(down ? walk : null)
  }
  const toggleDrive = () => {
    if (!connected) { setPanel('tools'); return }
    if (armed) { setArmed(false); return }
    setReplay(false)
    setPanel(null)
    changeCamera('robot')
    setArmed(true)
  }

  return <section className="world-panel" ref={panel} aria-labelledby="map-heading"
    onKeyDown={event => {
      if (event.key === 'Escape') {
        setArmed(false)
        setPanel(null)
      }
    }}>
    <header className="map-heading">
      <div><h1 id="map-heading">Baustellenkarte</h1><span className="simulation-label">Simulation</span></div>
      <div className="map-actions">
        {local && <button className="button secondary drive-toggle" type="button"
          aria-pressed={armed} onClick={toggleDrive} disabled={reading || replay}>
          <Gamepad2 size={16} />{armed ? 'Steuerung beenden' : 'B2 steuern'}
        </button>}
        <button className="button primary" onClick={() => replay ? finishReplay() : void startReplay()} disabled={reading || !site}>
          <Play size={16} />
          {reading ? 'Rundgang wird geladen …' : replay ? 'Ergebnisse anzeigen' : completed ? 'Rundgang erneut abspielen' : 'Simulierten Rundgang starten'}
        </button>
      </div>
    </header>
    {(replayError || error) && <p className="notice error" role="alert">{replayError || error}</p>}
    {run && (replay || completed) && <div className="simulation-run">
      <p role="status"><strong>{completed ? 'Rundgang abgeschlossen' : 'Rundgang läuft'}</strong>
        <span>Aufzeichnung · {inspections.size} von {site?.ladders.length ?? 0} Leitern geprüft · Befunde aus Simulationsdaten</span></p>
      {completed && <div className="simulation-downloads">
        <a className="button secondary" href={run.csvUrl} download><Download size={15} /> CSV</a>
        <a className="button secondary" href={run.jsonUrl} download><Download size={15} /> JSON</a>
        <a className="button secondary" href={run.zipUrl} download><Download size={15} /> Alle PDFs</a>
      </div>}
    </div>}
    <div className="world-frame">
      <div className="map-toolbar">
        <div className="map-toolbar-group">
          {picker}
          <button className="button map-tool" aria-expanded={sidePanel === 'ladders'} onClick={() => {
            setSelected(null)
            if (mode === 'ladder') changeCamera('orbit')
            setPanel(sidePanel === 'ladders' ? null : 'ladders')
          }}><List size={16} />{site ? `${site.ladders.length} Leitern` : 'Leitern'}</button>
        </div>
        <div className="map-toolbar-group">
          <label className="wall-control">
            <span>Wände</span>
            <input type="range" min="0" max="100" value={walls} onChange={event => setWalls(Number(event.target.value))}
              aria-label="Deckkraft der Wände" />
          </label>
          <button className="button map-tool" aria-expanded={sidePanel === 'tools'} onClick={() => setPanel(sidePanel === 'tools' ? null : 'tools')}>
            <SlidersHorizontal size={16} /><span>Simulationswerkzeuge</span>
          </button>
          {document.fullscreenEnabled && <button className="icon-button" onClick={() => {
            const result = fullscreen ? document.exitFullscreen() : panel.current?.requestFullscreen()
            void result?.catch(() => {})
          }} aria-label={fullscreen ? 'Vollbild verlassen' : 'Vollbild öffnen'} title={fullscreen ? 'Vollbild verlassen' : 'Vollbild öffnen'}>
            {fullscreen ? <Minimize size={17} /> : <Maximize size={17} />}
          </button>}
        </div>
      </div>
      <div className="world-stage">
        <Suspense fallback={<p className="three-error">3D-Szene wird geladen …</p>}>
          {site ? <Scene3D site={site} livePose={pose} replay={replay ? trace : null} mode={mode} reset={reset}
            step={step} walls={walls} selected={selected} driving={armed} inspections={inspections} select={choose}
            onReplayProgress={setProgress} onReplayEnd={finishReplay} />
            : <p className="three-error" role="status">{siteError || 'Karte wird geladen …'}</p>}
        </Suspense>
        <div className="viewport-controls">
          <button className="icon-button" onClick={() => changeCamera(mode)} aria-label="Kamera zurücksetzen" title="Kamera zurücksetzen"><RotateCcw size={17} /></button>
          {(mode === 'walk' || armed) && <div className="direction-pad" role="group" aria-label={armed ? 'Roboter lenken' : 'Gehrichtung'}>
            {movement.map(({ key, walk, icon: Icon, label }) => <button className="icon-button" key={key} aria-label={label}
              onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); press(key, walk, true) }}
              onLostPointerCapture={() => press(key, walk, false)} onPointerUp={() => press(key, walk, false)}
              onKeyDown={event => { if (event.key === ' ' || event.key === 'Enter') { event.preventDefault(); press(key, walk, true) } }}
              onKeyUp={() => press(key, walk, false)} onBlur={() => press(key, walk, false)}><Icon size={16} /></button>)}
          </div>}
        </div>
        {sidePanel && <aside className="map-drawer" aria-label={sidePanel === 'ladders' ? 'Leiterdetails' : 'Simulationswerkzeuge'}>
          <header className="drawer-heading">
            <h2>{sidePanel === 'tools' ? 'Simulationswerkzeuge' : chosen ? chosen.ladder_id : 'Leitern'}</h2>
            <button className="icon-button" aria-label="Seitenbereich schließen" onClick={() => setPanel(null)}><X size={19} /></button>
          </header>
          {sidePanel === 'tools' ? <div className="drawer-content">
            <div className="mode-picker" role="group" aria-label="Kameramodus">
              {cameraModes.map(({ value, label, icon: Icon }) => <button className="button secondary" key={value}
                aria-pressed={mode === value} onClick={() => changeCamera(value)}><Icon size={15} />{label}</button>)}
            </div>
            <p className="muted-text">{mode === 'walk' ? 'Mit WASD gehen und zum Umsehen ziehen.' : 'Zum Drehen ziehen, zum Zoomen scrollen.'}</p>
            {local && !connected && <div className="drive-section">
              <h3>Unitree B2</h3>
              <p className="muted-text">{mismatch ? 'Der lokale Simulator verwendet eine andere Kartenversion.' : 'Lokalen MuJoCo-Dienst starten.'}</p>
              <code>./leitstand/start-mujoco.sh</code>
            </div>}
          </div> : chosen ? <div className="drawer-content">
            <button className="text-button" onClick={() => { setSelected(null); changeCamera('orbit') }}><ArrowLeft size={15} /> Alle Leitern</button>
            <p className="muted-text">{ladderType(chosen)} · {zone(chosen.room)}</p>
            <span className={`map-status ${outcome(chosenInspection).css}`}>{outcome(chosenInspection).label}</span>
            {chosenInspection ? <>
              {!!chosenInspection.reasons.length && <ul className="simulation-findings">{chosenInspection.reasons.map((reason, index) =>
                <li key={index}>{reason}</li>)}</ul>}
              {!!chosenInspection.openItems.length && <details className="simulation-findings" open={chosenInspection.verdict === 'PLEASE_CHECK'}>
                <summary>Offene Prüfpunkte ({chosenInspection.openItems.length})</summary>
                <ul>{chosenInspection.openItems.map((item, index) => <li key={index}>{item}</li>)}</ul>
              </details>}
              <figure className="simulation-photo"><a href={chosenInspection.photoUrl} target="_blank" rel="noreferrer">
                <img src={chosenInspection.photoUrl} alt={`MuJoCo-Kamerabild von Leiter ${chosen.ladder_id}`} loading="lazy" /></a>
                <figcaption>Aufnahme aus dem simulierten Rundgang</figcaption></figure>
              <a className="button secondary" href={chosenInspection.pdfUrl} download><Download size={15} /> Prüfprotokoll</a>
            </> : <p className="muted-text">{completed ? 'Im aufgezeichneten Rundgang nicht erreicht.' : 'Ein Prüfbefund erscheint, wenn der B2 die Leiter im Rundgang erreicht.'}</p>}
            <dl className="map-facts">
              {chosen.inventory_number && <div><dt>Inventarnummer</dt><dd>{chosen.inventory_number}</dd></div>}
              <div><dt>{chosen.ladder_type === 'leaning' ? 'Holmlänge' : 'Höhe'}</dt><dd>{format(chosen.length_m, 2)} m</dd></div>
              {chosen.angle_deg !== null && <div><dt>Anstellwinkel</dt><dd>{format(chosen.angle_deg, 0)}°</dd></div>}
              <div><dt>Unterkante</dt><dd>{format(chosen.base_height_m * 100)} cm</dd></div>
            </dl>
            {site?.textures[`label_${chosen.ladder_id}`] && <figure className="inspector-sticker">
              <img src={site.textures[`label_${chosen.ladder_id}`]} alt="Prüfaufkleber aus der Simulation" />
              <figcaption>Prüfaufkleber im Modell</figcaption>
            </figure>}
            <button className="button secondary" onClick={() => changeCamera('ladder')}><Crosshair size={16} /> Leiter fokussieren</button>
          </div> : <div className="map-ladder-list">
            {site?.ladders.map(ladder => <button key={ladder.ladder_id} onClick={() => choose(ladder.ladder_id)}>
              <i className={`status-dot ${outcome(inspections.get(ladder.ladder_id)).css}`} /><strong>{ladder.ladder_id}</strong>
              <span>{outcome(inspections.get(ladder.ladder_id)).label}</span><ArrowRight size={15} />
            </button>)}
          </div>}
        </aside>}
      </div>
      <footer className="map-footer">
        <div aria-label="Legende" className="map-status-key">
          <span><i className="status-dot green" />In Ordnung</span>
          <span><i className="status-dot amber" />Bitte prüfen</span>
          <span><i className="status-dot red" />Nicht in Ordnung</span>
          <span><i className="status-dot pending" />Nicht geprüft</span>
        </div>
        <span>{armed ? 'W/S vor und zurück · A/D drehen · Q/E seitwärts' : 'Ziehen zum Drehen · Scrollen zum Zoomen'}</span>
      </footer>
    </div>
  </section>
}
