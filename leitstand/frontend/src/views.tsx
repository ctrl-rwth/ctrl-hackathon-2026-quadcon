import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, AlertCircle, ArrowDownToLine, ArrowRight, Battery, Check, CheckCircle2, ChevronRight, CirclePause,
  ClipboardList, Crosshair, FileText, History, ListFilter, MapPin, Play, Radio, Route, Search, Square, X,
} from 'lucide-react'
import { api, localSession, readOnly } from './api'
import {
  activePatrol, ladderType, patrolText, statusClass, statusIcon, statusText, timeText,
  type Detail, type FeedEvent, type Inspection, type Ladder, type Preflight, type Snapshot, type Status,
} from './model'
import { asset } from './SiteMap'
import { demo } from './useLeitstand'

export const errorText = (error: unknown) => error instanceof Error ? error.message : 'Die Anfrage ist fehlgeschlagen.'
export const ladderTitle = (id: string) => id.startsWith('UNIDENTIFIED-') ? `Unbekannt #${id.split('-').at(-1)}` : id

export function StatusBadge({ status }: { status: Status }) {
  return <span className={`status-badge ${statusClass[status]}`}><b>{statusIcon[status]}</b>{statusText[status]}</span>
}

export function Metrics({ state, filter }: { state: Snapshot; filter: (status: Status | '') => void }) {
  const metrics = [
    { id: '', label: 'Leitern gesamt', icon: ClipboardList, style: 'indigo' },
    { id: 'OK', label: 'In Ordnung', icon: CheckCircle2, style: 'green' },
    { id: 'PLEASE_CHECK', label: 'Bitte prüfen', icon: AlertCircle, style: 'amber' },
    { id: 'NOT_OK', label: 'Nicht in Ordnung', icon: X, style: 'red' },
  ] as const
  return <div className="metrics">{metrics.map(({ id, label, icon: Icon, style }) =>
    <button key={id} className="metric" onClick={() => filter(id)}>
      <span className={`metric-icon ${style}`}><Icon size={20} strokeWidth={2} /></span>
      <ArrowRight className="metric-arrow" size={16} />
      <strong>{id ? state.ladders.filter(ladder => ladder.status === id).length : state.ladders.length}</strong>
      <span>{label}</span>
    </button>)}</div>
}

function eventTitle(event: FeedEvent) {
  const id = typeof event.data.ladderId === 'string' ? ladderTitle(event.data.ladderId) : null
  switch (event.type) {
    case 'inspection.completed': return id ? `Leiter ${id} geprüft` : 'Leiter geprüft'
    case 'ladder.detected': return id ? `Leiter ${id} erfasst` : 'Leiter erfasst'
    case 'inspection.started': return 'Prüfung begonnen'
    case 'patrol.state': return `Rundgang · ${patrolText[String(event.data.state)] ?? event.data.state}`
    case 'connection.lost': return 'Roboterverbindung unterbrochen'
    case 'connection.restored': return 'Roboter wieder verbunden'
    case 'audit.created': return 'Audit-Eintrag hinzugefügt'
    default: return 'Warnmeldung'
  }
}

export function EventList({ events, state, full = false, streaming, offline }: {
  events: FeedEvent[]; state: Snapshot; full?: boolean; streaming: boolean; offline: boolean
}) {
  const history = [...state.ladders].filter(ladder => ladder.lastInspectedAt).sort((a, b) =>
    Date.parse(b.lastInspectedAt!) - Date.parse(a.lastInspectedAt!)).map((ladder, index) => ({
    id: -index - 1, type: 'inspection.completed', at: ladder.lastInspectedAt!,
    source: ladder.source, data: { ladderId: ladder.ladderId, status: ladder.status },
  }))
  const feed: FeedEvent[] = events.length ? events : history
  return <section className={`panel event-panel ${full ? 'full-events' : ''}`}>
    <header className="panel-header">
      <div className="panel-title"><span className="panel-icon"><Activity size={19} /></span>
        <div><h2>Ereignisse</h2><p>{events.length ? 'Laufende Meldungen' : 'Letzte Prüfergebnisse'}</p></div></div>
      <span className={`live-tag ${streaming ? 'green' : 'muted'}`}><i />{streaming ? 'Live' : offline ? 'Archiv' : 'Abruf'}</span>
    </header>
    <div className="event-list">
      {feed.length === 0 && <p className="empty">Es liegen noch keine Ereignisse vor.</p>}
      {feed.slice(0, full ? 40 : 5).map(event => {
        const status = event.data.status as Status | undefined
        const subtitle = typeof event.data.message === 'string' ? event.data.message : status ? statusText[status] : null
        const style = event.type === 'alert.raised' ? 'red' : status ? statusClass[status] : 'indigo'
        return <div className="event-row" key={event.id}>
          <span className={`event-icon ${style}`}>{status ? statusIcon[status] : <Activity size={15} />}</span>
          <div><strong>{eventTitle(event)}</strong><p>{subtitle || (event.source === 'simulated' ? 'Simulation' : 'Leitstand')}</p></div>
          <time dateTime={event.at}>{timeText(event.at)}</time>
        </div>
      })}
    </div>
  </section>
}

export function LadderTable({ ladders, status, setStatus, select, compact = false, all }: {
  ladders: Ladder[]; status: Status | ''; setStatus: (status: Status | '') => void;
  select: (id: string) => void; compact?: boolean; all?: () => void
}) {
  const [query, setQuery] = useState('')
  const shown = ladders.filter(ladder => {
    const search = query.toLocaleLowerCase('de-DE').trim()
    return (!status || ladder.status === status) &&
      `${ladder.ladderId} ${ladderTitle(ladder.ladderId)} ${ladderType(ladder.ladderType)} ${ladder.zone ?? ''}`.toLocaleLowerCase('de-DE').includes(search)
  })
  return <section className="panel ladder-panel">
    <header className="panel-header">
      {compact ? <div className="panel-title"><span className="panel-icon"><ClipboardList size={19} /></span>
        <div><h2>Leiterregister</h2><p>{ladders.length} {ladders.length === 1 ? 'erfasste Leiter' : 'erfasste Leitern'}</p></div></div>
        : <p className="muted-text">{shown.length} von {ladders.length} Leitern</p>}
      <div className="table-actions">
        <label className="search-field"><Search size={16} /><input value={query} onChange={event => setQuery(event.target.value)}
          placeholder="Leiter suchen" aria-label="Leiter suchen" /></label>
        <label className="filter-field"><ListFilter size={16} /><select aria-label="Status filtern" value={status}
          onChange={event => setStatus(event.target.value as Status | '')}>
          <option value="">Alle Status</option>
          {Object.entries(statusText).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
      </div>
    </header>
    <div className="table-scroll"><table>
      <thead><tr><th>Leiter-ID</th><th>Typ</th><th>Status</th><th>Letzte Prüfung</th><th><span className="sr-only">Details</span></th></tr></thead>
      <tbody>{shown.slice(0, compact ? 5 : undefined).map(ladder =>
        <tr key={ladder.ladderId}>
          <td><button className="table-link" onClick={() => select(ladder.ladderId)}><span className="ladder-glyph" aria-hidden="true">╫</span>{ladderTitle(ladder.ladderId)}</button></td>
          <td>{ladderType(ladder.ladderType)}</td>
          <td><StatusBadge status={ladder.status} /></td>
          <td>{timeText(ladder.lastInspectedAt, true)}</td>
          <td><button className="icon-button row-arrow" aria-label={`Details zu ${ladderTitle(ladder.ladderId)}`} onClick={() => select(ladder.ladderId)}><ChevronRight size={18} /></button></td>
        </tr>)}</tbody>
    </table></div>
    {shown.length === 0 && <p className="empty">Keine passenden Leitern.</p>}
    {compact && shown.length > 5 && <button className="text-button table-more" onClick={all}>Alle Leitern anzeigen <ArrowRight size={16} /></button>}
  </section>
}

export function RobotSummary({ state, connected }: { state: Snapshot; connected: boolean }) {
  const robot = state.robot
  return <div className="robot-summary">
    <span><Radio size={16} />{connected && robot.connected ? 'Roboter verbunden' : connected ? 'Roboter offline' : 'Demo-Datensatz'}</span>
    {robot.batteryPercent != null && <span><Battery size={17} />{Math.round(robot.batteryPercent)} % Akku</span>}
    {robot.localizationQuality != null && <span><Crosshair size={16} />{Math.round(robot.localizationQuality * 100)} % Lokalisierung</span>}
  </div>
}

export function PatrolPanel({ state, connected, start, command }: {
  state: Snapshot; connected: boolean; start: () => void; command: (path: string) => void
}) {
  const manager = connected && localSession && !state.publicDemo && state.user?.role === 'MANAGER'
  const patrol = state.patrol ?? state.lastCompletedPatrol
  return <section className="panel split-panel">
    <header className="panel-header"><div className="panel-title"><span className="panel-icon"><Route size={20} /></span>
      <div><h2>Rundgang</h2><p>{patrol ? patrolText[patrol.state] ?? patrol.state : 'Kein aktiver Rundgang'}</p></div></div>
      {manager && !activePatrol(patrol) && <button className="button primary" onClick={start}><Play size={16} /> Rundgang starten</button>}</header>
    <div className="section-body">
      <RobotSummary state={state} connected={connected} />
      {patrol && <dl className="facts"><div><dt>Begonnen</dt><dd>{timeText(patrol.startedAt, true)}</dd></div>
        <div><dt>Gefunden</dt><dd>{patrol.laddersFound ?? '—'}</dd></div><div><dt>Geprüft</dt><dd>{patrol.laddersInspected ?? '—'}</dd></div></dl>}
      {manager && (activePatrol(state.patrol) || (state.demoMode && state.robot.emergencyStopActive)) && <div className="inline-buttons">
        {state.patrol?.state === 'RUNNING' && <button className="button secondary" onClick={() => command(`/api/patrols/${state.patrol!.id}/pause`)}><CirclePause size={16} /> Pausieren</button>}
        {state.patrol?.state === 'PAUSED' && <button className="button secondary" onClick={() => command(`/api/patrols/${state.patrol!.id}/resume`)}><Play size={16} /> Fortsetzen</button>}
        {activePatrol(state.patrol) && <button className="button secondary" onClick={() => command(`/api/patrols/${state.patrol!.id}/abort`)}><Square size={15} /> Abbrechen</button>}
        {state.demoMode && state.robot.emergencyStopActive && <button className="button secondary" onClick={() => command('/api/robot/emergency-stop/release')}>Simulierten Notaus lösen</button>}
      </div>}
      {!manager && <p className="muted-text">{readOnly || !connected || state.publicDemo ? 'Schreibgeschützte Ansicht' : 'Steuerung nur für die Rolle Manager'}</p>}
    </div>
  </section>
}

const offlineInspections = Object.values(demo.details).flatMap(detail => detail.history)

export function ExportButton({ connected, format, label = format.toUpperCase() }: {
  connected: boolean; format: 'csv' | 'json' | 'zip'; label?: string
}) {
  if (connected || format === 'zip') {
    return <a className="button secondary" href={connected ? asset(`/api/export?format=${format}`) : '/demo/protokolle.zip'} download>
      <ArrowDownToLine size={15} />{label}</a>
  }
  const download = () => {
    const csv = (value: string) => '"' + value.replaceAll('"', '""') + '"'
    const content = format === 'json' ? JSON.stringify(offlineInspections, null, 2) :
      '\ufeffLeiter;Ergebnis;Zeitpunkt;Quelle;Begründung\r\n' + offlineInspections.map(inspection =>
        [inspection.ladderId, statusText[inspection.verdict], inspection.receivedAt, inspection.source,
          inspection.reasons[0] ?? inspection.openItems[0] ?? ''].map(csv).join(';')).join('\r\n')
    const url = URL.createObjectURL(new Blob([content], { type: format === 'json' ? 'application/json' : 'text/csv;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `pruefprotokolle-simulation.${format}`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <button className="button secondary" onClick={download}><ArrowDownToLine size={15} />{label}</button>
}

export function Protocols({ connected, version, select }: { connected: boolean; version: number; select: (id: string) => void }) {
  const [result, setResult] = useState<{ inspections: Inspection[]; error: string } | null>(null)
  useEffect(() => {
    if (!connected) return
    const controller = new AbortController()
    api<Inspection[]>('/api/inspections', { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) })
      .then(inspections => setResult({ inspections, error: '' }))
      .catch(error => { if (!controller.signal.aborted) setResult({ inspections: [], error: errorText(error) }) })
    return () => controller.abort()
  }, [connected, version])
  const inspections = connected ? result?.inspections ?? [] : offlineInspections
  return <section className="panel">
    <header className="panel-header"><p className="muted-text">{inspections.length} gespeicherte Prüfungen</p>
      <div className="inline-buttons">{(['csv', 'json', 'zip'] as const).map(format =>
        <ExportButton key={format} format={format} connected={connected} />)}</div>
    </header>
    {connected && result?.error && <p className="empty error">{result.error}</p>}
    {connected && !result && <p className="empty">Protokolle werden geladen …</p>}
    <div className="table-scroll"><table><thead><tr><th>Leiter</th><th>Ergebnis</th><th>Zeitpunkt</th><th>Protokoll</th></tr></thead>
      <tbody>{inspections.map(ins => <tr key={ins.id}>
        <td><button className="text-button" onClick={() => select(ins.ladderId)}>{ladderTitle(ins.ladderId)}</button></td>
        <td><StatusBadge status={ins.verdict} /> {ins.source === 'simulated' && <small className="source-pill">SIMULATION</small>}</td>
        <td>{timeText(ins.receivedAt, true)}</td>
        <td>{asset(ins.pdfUrl) && <a className="text-button" href={asset(ins.pdfUrl)} target="_blank" rel="noreferrer"><FileText size={16} /> PDF</a>}</td>
      </tr>)}</tbody></table></div>
  </section>
}

const ackTypes = [
  ['SEEN', 'Zur Kenntnis genommen'], ['LADDER_BLOCKED', 'Leiter gesperrt'],
  ['REPAIR_ORDERED', 'Reparatur beauftragt'], ['RECHECK_REQUESTED', 'Nachprüfung angefordert'], ['COMMENT', 'Kommentar'],
]
const itemStatus: Record<string, string> = { OK: 'In Ordnung', DEFECT: 'Mangel', NOT_CHECKED: 'Nicht geprüft', NOT_APPLICABLE: 'Entfällt' }

export function LadderDetail({ id, connected, manager, version, refresh }: {
  id: string; connected: boolean; manager: boolean; version: number; refresh: () => void
}) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [selected, setSelected] = useState('')
  const [loadError, setLoadError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [sending, setSending] = useState(false)
  const [reload, setReload] = useState(0)
  const path = `/api/ladders/${encodeURIComponent(id)}`
  useEffect(() => {
    if (!connected) return
    const controller = new AbortController()
    api<Detail>(path, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) }).then(value => {
      setDetail(value)
      setLoadError('')
    }).catch(error => { if (!controller.signal.aborted) setLoadError(errorText(error)) })
    return () => controller.abort()
  }, [path, connected, reload, version])
  const current = connected ? detail : demo.details[id]
  const ins = current?.history.find(record => record.id === selected) ?? current?.latest
  const acknowledge = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setSending(true)
    setFeedback('')
    try {
      await api(path + '/acknowledgements', { post: true, body: Object.fromEntries(form) })
      setFeedback('Eintrag gespeichert.')
      setReload(value => value + 1)
      refresh()
    } catch (error) { setFeedback(errorText(error)) }
    finally { setSending(false) }
  }
  return <>
    {loadError && connected && <p className="error" role="alert">{loadError}</p>}
    {!current && <p className="muted-text">{connected ? 'Leiterdetails werden geladen …' : 'Für diese Leiter fehlen Offline-Daten.'}</p>}
    {current && <>
      <div className="detail-meta"><StatusBadge status={current.status} /><span>{ladderType(current.ladderType)}</span>
        {current.source === 'simulated' && <small className="source-pill">SIMULATION</small>}
        {current.acknowledged && <span><Check size={15} /> Quittiert</span>}</div>
      {current.pose && <p className="detail-coordinates"><MapPin size={16} /> x {current.pose.x.toFixed(2)} m · y {current.pose.y.toFixed(2)} m</p>}
      {current.history.length > 0 && <label className="field">Prüfung <select value={ins?.id ?? ''} onChange={event => setSelected(event.target.value)}>
        {current.history.map(record => <option value={record.id} key={record.id}>{timeText(record.receivedAt, true)} · {statusText[record.verdict]}</option>)}
      </select></label>}
      {!ins && <p className="muted-text">Für diese Leiter liegt noch keine Prüfung vor.</p>}
      {ins && <div className="detail-content">
        <div className="detail-subtitle"><h3>Prüfergebnis</h3>{asset(ins.pdfUrl) && <a className="button secondary" href={asset(ins.pdfUrl)} target="_blank" rel="noreferrer"><FileText size={16} /> PDF öffnen</a>}</div>
        <StatusBadge status={ins.verdict} />
        {!!(ins.reasons.length || ins.openItems.length) && <ul className="reason-list">{[...ins.reasons, ...ins.openItems].map((reason, index) => <li key={index}>{reason}</li>)}</ul>}
        <dl className="facts">
          <div><dt>Nächste Prüfung</dt><dd>{ins.nextInspection || '—'}</dd></div>
          <div><dt>Plakette lesbar</dt><dd>{typeof ins.label?.readable === 'boolean' ? ins.label.readable ? 'Ja' : 'Nein' : '—'}</dd></div>
          <div><dt>Anstellwinkel</dt><dd>{typeof ins.measurements?.leanAngleDeg === 'number' ? `${ins.measurements.leanAngleDeg}°` : '—'}</dd></div>
        </dl>
        {!!ins.evidence.length && <div className="evidence-grid">{ins.evidence.map(evidence => <a key={evidence.id}
          href={asset(evidence.url)} target="_blank" rel="noreferrer">
          {['photo', 'depth'].includes(evidence.type) && <img src={asset(evidence.url)} loading="lazy" alt={evidence.role === 'label' ? 'Prüfplakette' : 'Leiterbeleg'} />}
          <span>{evidence.role === 'label' ? 'Prüfplakette' : evidence.role === 'overview' ? 'Übersichtsbild' : 'Beleg öffnen'}</span>
        </a>)}</div>}
        <details className="checklist"><summary>Checkliste · {ins.items.length} Prüfpunkte</summary>
          {ins.items.map(item => <div className="check-row" key={item.id}>
            <div><strong>{item.number} {item.label}</strong>{item.remark && <small>{item.remark}</small>}</div><span>{itemStatus[item.status] ?? item.status}</span>
          </div>)}</details>
      </div>}
      {manager && <form className="detail-content form" onSubmit={acknowledge}>
        <h3>Maßnahme dokumentieren</h3>
        <label className="field">Maßnahme <select name="kind">{ackTypes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label className="field">Kommentar <textarea name="comment" maxLength={1000} rows={2} /></label>
        <button className="button primary" disabled={sending}>Speichern</button>
        {feedback && <p role="status">{feedback}</p>}
      </form>}
      {!!current.audit.length && <div className="detail-content"><h3><History size={17} /> Audit-Verlauf</h3>
        {current.audit.map(entry => <div key={entry.id} className="check-row"><div>{entry.user} · {entry.action}<small>{entry.detail}</small></div><time>{timeText(entry.at, true)}</time></div>)}
      </div>}
    </>}
  </>
}

export function StartForm({ onStarted }: { onStarted: () => void }) {
  const [preflight, setPreflight] = useState<Preflight | null>(null)
  const [error, setError] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    api<Preflight>('/api/patrols/preflight').then(value => { if (!cancelled) setPreflight(value) })
      .catch(error => { if (!cancelled) setError(errorText(error)) })
    return () => { cancelled = true }
  }, [attempt])
  const start = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!preflight?.ok || !confirmed) return
    setBusy(true)
    setError('')
    try {
      await api('/api/patrols', { post: true, body: { scope: { kind: 'all' }, confirmedAreaClear: true } })
      onStarted()
    } catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }
  return <form onSubmit={start} className="form">
    <p className="muted-text">Startprüfung für die gesamte Baustelle</p>
    {preflight?.checks.map(check => <div className="preflight-row" key={check.id}>
      {check.ok ? <CheckCircle2 size={17} className="green-text" /> : <AlertCircle size={17} className="error" />}{check.detail}</div>)}
    {!preflight && !error && <p>Startprüfung läuft …</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <label className="checkbox"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> Bereich ist frei.</label>
    <div className="inline-buttons">
      <button className="button primary" disabled={!preflight?.ok || !confirmed || busy}><Play size={15} /> Rundgang starten</button>
      <button type="button" className="button secondary" onClick={() => { setError(''); setPreflight(null); setAttempt(value => value + 1) }}>Erneut prüfen</button>
    </div>
  </form>
}

export function LoginForm({ onLogin }: { onLogin: () => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const login = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api('/api/login', { post: true, body: Object.fromEntries(new FormData(event.currentTarget)) })
      onLogin()
    } catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }
  return <form className="form" onSubmit={login}>
    <label className="field">Name <input name="name" required maxLength={60} autoComplete="username" /></label>
    <label className="field">PIN <input name="pin" type="password" inputMode="numeric" required autoComplete="current-password" /></label>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="button primary" disabled={busy}>Anmelden</button>
  </form>
}

export function ModalTitle({ children, close }: { children: ReactNode; close: () => void }) {
  return <div className="modal-title"><h2 id="modal-heading">{children}</h2><button className="icon-button" onClick={close} aria-label="Schließen"><X size={21} /></button></div>
}
