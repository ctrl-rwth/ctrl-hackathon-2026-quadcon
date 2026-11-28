import '@fontsource-variable/inter'
import './styles.css'
import { useEffect, useRef, useState, type MouseEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, CircleUserRound, FileText, FlaskConical, LogIn, LogOut, OctagonX, Play, ShieldCheck, X } from 'lucide-react'
import { api, localSession, readOnly } from './api'
import { activePatrol, patrolText, type Status } from './model'
import { SiteMap } from './SiteMap'
import { useLeitstand } from './useLeitstand'
import { WorldView } from './WorldView'
import {
  EventList, ExportButton, LadderDetail, LadderTable, LoginForm, Metrics, ModalTitle, PatrolPanel, Protocols, StartForm,
  errorText, ladderTitle,
} from './views'

const pages = [
  { path: '/', label: 'Karte', subtitle: '' },
  { path: '/leitern', label: 'Leiterregister', subtitle: 'Prüfergebnisse und Maßnahmen' },
  { path: '/rundgaenge', label: 'Rundgänge', subtitle: 'Status und Fortschritt der Baustellenrunde' },
  { path: '/uebersicht', label: 'Übersicht', subtitle: 'Roboterstatus und Leiterprüfungen' },
  { path: '/protokolle', label: 'Prüfprotokolle', subtitle: 'Prüfergebnisse und Exporte' },
  { path: '/ereignisse', label: 'Ereignisse', subtitle: 'Meldungen aus dem laufenden Prüfbetrieb' },
] as const

const navigation = pages.slice(0, 3)

type Dialog = { type: 'detail'; id: string } | { type: 'login' | 'start' }

function App() {
  const { state, live, issue, map, streaming, events, refresh, reconnect, detailVersion } = useLeitstand()
  const [path, setPath] = useState(location.pathname.replace(/\/$/, '') || '/')
  const [status, setStatus] = useState<Status | ''>('')
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [stopping, setStopping] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const page = pages.find(item => item.path === path) ?? pages[0]
  const connected = !!live
  const controls = connected && localSession && !state.publicDemo && !!state.user
  const manager = controls && state.user?.role === 'MANAGER'

  useEffect(() => {
    const change = () => { setPath(location.pathname.replace(/\/$/, '') || '/'); setStatus('') }
    window.addEventListener('popstate', change)
    return () => window.removeEventListener('popstate', change)
  }, [])
  useEffect(() => { document.title = `${page.label} · Ladder Guardian` }, [page])
  useEffect(() => {
    const element = modal.current
    if (dialog && element && !element.open) element.showModal()
    if (!dialog && element?.open) element.close()
  }, [dialog])

  function navigate(next: string, filter: Status | '' = '') {
    if (location.pathname !== next) history.pushState(null, '', next)
    setDialog(null)
    setPath(next)
    setStatus(filter)
    window.scrollTo({ top: 0 })
  }

  function navigateLink(event: MouseEvent<HTMLAnchorElement>, next: string) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    navigate(next)
  }

  const select = (id: string) => setDialog({ type: 'detail', id })
  const close = () => setDialog(null)
  const start = () => setDialog({ type: 'start' })
  const command = async (endpoint: string) => {
    const stop = endpoint === '/api/robot/emergency-stop'
    if (!controls || (stop ? stopping : busy || stopping)) return
    const setPending = stop ? setStopping : setBusy
    setPending(true)
    setNotice(null)
    try {
      await api(endpoint, { post: true })
      if (endpoint === '/api/logout') reconnect()
      else {
        refresh()
        setNotice({ error: false, text: stop ? 'Notaus ausgelöst.' : 'Aktion ausgeführt.' })
      }
    } catch (error) { setNotice({ error: true, text: errorText(error) }) }
    finally { setPending(false) }
  }

  const modeText = connected ? (readOnly || state.publicDemo) ? 'Öffentliche Demo · Schreibgeschützt' : 'Simulierter Roboter und simulierte Prüfdaten'
    : issue === 'login' ? 'Demo-Daten · Für Live-Daten lokal anmelden'
    : issue === 'loading' ? 'Verbindung wird geprüft · Demo-Daten'
    : 'Demo-Daten · Kein Backend verbunden'

  return <div className="shell">
    <a className="skip-link" href="#hauptinhalt">Zum Inhalt</a>
    <header className="topbar">
      <div className="topbar-inner">
        <a href="/" className="brand" onClick={event => navigateLink(event, '/')}>
          <ShieldCheck size={24} strokeWidth={1.65} /><strong>Ladder Guardian</strong>
        </a>
        <nav className="main-nav" aria-label="Hauptnavigation">
          {navigation.map(({ path: next, label }) => {
            const current = page.path === next || (next === '/leitern' && page.path === '/protokolle') ||
              (next === '/rundgaenge' && page.path === '/ereignisse') || (next === '/' && page.path === '/uebersicht')
            return <a key={next} href={next} aria-current={current ? 'page' : undefined}
              onClick={event => navigateLink(event, next)}>{label}</a>
          })}
        </nav>
        <div className="account-actions">
          {page.path !== '/' && controls && <button className="button danger" onClick={() => void command('/api/robot/emergency-stop')}
            disabled={stopping}><OctagonX size={16} /> Notaus</button>}
          {localSession && issue === 'login' && <button className="button secondary" onClick={() => setDialog({ type: 'login' })}>
            <LogIn size={16} /> Anmelden
          </button>}
          {controls && <button className="icon-button" onClick={() => void command('/api/logout')} disabled={busy}
            aria-label="Abmelden" title={`${state.user?.name} · Abmelden`}><LogOut size={18} /></button>}
          {connected && !localSession && <span title="Schreibgeschützter Zugang" className="read-only-label"><CircleUserRound size={16} /> Lesezugriff</span>}
        </div>
      </div>
    </header>
    <main id="hauptinhalt" className={page.path === '/' ? 'map-page' : 'content-page'}>
        {page.path !== '/' && <div className="page-heading">
          <div><h1>{page.label}</h1><p>{page.subtitle}</p></div>
          {page.path === '/leitern' && <div className="inline-buttons">
            <ExportButton connected={connected} format="csv" label="CSV exportieren" />
            <a href="/protokolle" className="button secondary" onClick={event => navigateLink(event, '/protokolle')}>
              <FileText size={16} /> Prüfprotokolle
            </a>
          </div>}
          {page.path === '/rundgaenge' && <a href="/ereignisse" className="button secondary"
            onClick={event => navigateLink(event, '/ereignisse')}>Ereignisse</a>}
          {page.path === '/uebersicht' && (manager && !activePatrol(state.patrol) ?
            <button className="button primary" onClick={start}><Play size={16} /> Rundgang starten</button> :
            <button className="button secondary" onClick={() => navigate('/rundgaenge')}>Rundgang ansehen <ArrowRight size={16} /></button>)}
        </div>}
        {page.path !== '/' && (state.demoMode || !live || readOnly) && <div className="simulation-banner" role="status">
          <span className="simulation-icon"><FlaskConical size={20} /></span>
          <div><strong>SIMULATION</strong><span>{modeText}</span></div>
        </div>}
        {notice && <div className={`notice ${notice.error ? 'error' : ''}`} role={notice.error ? 'alert' : 'status'}>{notice.text}
          <button className="icon-button" aria-label="Meldung schließen" onClick={() => setNotice(null)}><X size={17} /></button></div>}
        {page.path !== '/' && state.robot.emergencyStopActive && <div className="notice error" role="alert"><OctagonX size={18} /> Notaus aktiv</div>}
        {page.path === '/' && <WorldView />}
        {page.path === '/uebersicht' && <>
          <Metrics state={state} filter={value => navigate('/leitern', value)} />
          <div className="dashboard-grid">
            <SiteMap state={state} map={map} select={select} />
            <EventList state={state} events={events} streaming={streaming} offline={!connected} />
          </div>
          <LadderTable ladders={state.ladders} status={status} setStatus={setStatus} select={select} compact all={() => navigate('/leitern', status)} />
        </>}
        {page.path === '/leitern' && <LadderTable ladders={state.ladders} status={status} setStatus={setStatus} select={select} />}
        {page.path === '/rundgaenge' && <>
          <PatrolPanel state={state} start={start} command={endpoint => void command(endpoint)} connected={connected} />
          <SiteMap state={state} map={map} select={select} />
        </>}
        {page.path === '/protokolle' && <Protocols connected={connected} version={detailVersion} select={select} />}
        {page.path === '/ereignisse' && <EventList state={state} events={events} streaming={streaming} offline={!connected} full />}
    </main>
    <dialog ref={modal} className={dialog?.type === 'detail' ? 'drawer' : 'modal'} aria-labelledby="modal-heading"
      onCancel={close} onClick={event => { if (event.target === event.currentTarget) close() }}>
      {dialog && <div className="modal-body">
        <ModalTitle close={close}>{dialog.type === 'detail' ? `Leiter ${ladderTitle(dialog.id)}` : dialog.type === 'login' ? 'Lokal anmelden' : 'Rundgang starten'}</ModalTitle>
        {dialog.type === 'detail' && <LadderDetail key={dialog.id} id={dialog.id} connected={connected} manager={!!manager} version={detailVersion} refresh={refresh} />}
        {dialog.type === 'login' && <LoginForm onLogin={() => { reconnect(); close() }} />}
        {dialog.type === 'start' && manager && <StartForm onStarted={() => { close(); refresh(); if (page.path !== '/') navigate('/rundgaenge') }} />}
      </div>}
    </dialog>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
