import { useEffect, useRef, useState } from 'react'
import { readOnly } from './api'

export type Vec3 = [number, number, number]
export type Quat = [number, number, number, number]
export type SimPose = { t: number; position: Vec3; rotation: Quat; yaw: number; joints: Record<string, number> }
export type SimGeom = {
  name: string; kind: string; size: Vec3; position: Vec3; rotation: Quat;
  color: Quat; material: string; texture: string | null; wall?: boolean
}
export type SimLadder = {
  ladder_id: string; aruco_id: number; ladder_type: 'leaning' | 'step'; room: string;
  position_map: [number, number]; label_point: Vec3; angle_deg: number | null; base_height_m: number;
  length_m: number; rung_count: number; state: string; truth_safe: boolean; kind: string;
  sticker: { next_month: number | null; next_year: number | null; grid_empty: boolean; dirty: boolean;
    facing_wall: boolean; torn: boolean }
}
export type Footprint = [[number, number], [number, number], number]
export type SimSite = {
  siteKey: string; bounds: [number, number, number, number]; geoms: SimGeom[];
  ladders: SimLadder[]; footprints: Footprint[]; accessories: SimGeom[]; start: SimPose;
  textures: Record<string, string>
}
export type MapEntry = { id: string; name: string; sceneUrl: string; replayUrl: string; replayVisits: number }
export type DriveKey = 'forward' | 'back' | 'left' | 'right' | 'sideLeft' | 'sideRight'
const controls: Record<string, DriveKey> = {
  KeyW: 'forward', ArrowUp: 'forward', KeyS: 'back', ArrowDown: 'back',
  KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right', KeyQ: 'sideLeft', KeyE: 'sideRight',
}
const local = !readOnly && ['127.0.0.1', 'localhost'].includes(location.hostname)
const simUrl = 'http://127.0.0.1:8091'

async function json<T>(path: string, signal: AbortSignal, localRequest = false): Promise<T> {
  const response = await fetch(path, {
    signal, cache: localRequest ? 'no-store' : 'default',
    ...(localRequest ? { credentials: 'omit' as const } : {}),
  })
  if (!response.ok) throw new Error('MuJoCo ist nicht erreichbar.')
  return response.json() as Promise<T>
}

export function useMapCatalog() {
  const [entries, setEntries] = useState<MapEntry[]>([])
  const [error, setError] = useState('')
  useEffect(() => {
    const cancel = new AbortController()
    json<MapEntry[]>('/mujoco/maps.json', cancel.signal).then(setEntries)
      .catch(() => { if (!cancel.signal.aborted) setError('Die Kartenliste konnte nicht geladen werden.') })
    return () => cancel.abort()
  }, [])
  return { entries, error }
}

export function useMujoco(entry: MapEntry) {
  const [site, setSite] = useState<SimSite | null>(null)
  const [pose, setPose] = useState<SimPose | null>(null)
  const [siteError, setSiteError] = useState('')
  const [mismatch, setMismatch] = useState(false)

  useEffect(() => {
    const cancel = new AbortController()
    json<SimSite>(entry.sceneUrl, cancel.signal).then(setSite)
      .catch(() => { if (!cancel.signal.aborted) setSiteError('Die Karte konnte nicht geladen werden.') })
    return () => cancel.abort()
  }, [entry.sceneUrl])
  useEffect(() => {
    if (!local || !site) return
    const cancel = new AbortController()
    let timer = 0
    const poll = async () => {
      let delay = 100
      try {
        const state = await json<{ siteKey: string; pose: SimPose; simulated: boolean }>(
          simUrl + '/state?site=' + encodeURIComponent(entry.id), AbortSignal.any([cancel.signal, AbortSignal.timeout(850)]), true,
        )
        if (cancel.signal.aborted) return
        const matches = state.simulated === true && state.siteKey === site.siteKey
        setMismatch(!matches)
        setPose(matches ? state.pose : null)
        if (!matches) delay = 1500
      } catch {
        if (!cancel.signal.aborted) {
          setPose(null)
          setMismatch(false)
          delay = 1500
        }
      }
      if (!cancel.signal.aborted) timer = window.setTimeout(poll, delay)
    }
    void poll()
    return () => { cancel.abort(); clearTimeout(timer) }
  }, [site, entry.id])

  return { site, pose, siteError, mismatch, local }
}

export function useDrive(enabled: boolean, site: string) {
  const [error, setError] = useState('')
  const elements = useRef(new Set<DriveKey>())
  const [client] = useState(() => local ? crypto.randomUUID() : '')
  const hold = (key: DriveKey, pressed: boolean) => {
    if (pressed) elements.current.add(key)
    else elements.current.delete(key)
  }
  useEffect(() => {
    elements.current.clear()
    if (!enabled || !local) return
    const keys = new Set<string>()
    const zero = { v: 0, turn: 0, lateral: 0 }
    let sending = false
    let wasMoving = false
    let finished = false
    const send = (motion: typeof zero) => fetch(simUrl + '/drive', {
      method: 'POST', signal: AbortSignal.timeout(450), credentials: 'omit', keepalive: !Object.values(motion).some(Boolean),
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ client, site, ...motion }),
    })
    const release = () => {
      keys.clear()
      elements.current.clear()
      if (wasMoving) {
        wasMoving = false
        void send(zero).catch(() => {})
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (!(event.code in controls)) return
      if (event.type === 'keyup') { keys.delete(event.code); return }
      if (event.metaKey || event.ctrlKey || event.altKey || document.fullscreenElement == null &&
          (event.target as HTMLElement).closest('input,textarea,select,[contenteditable],dialog')) return
      event.preventDefault()
      keys.add(event.code)
    }
    const tick = async () => {
      if (sending) return
      const pressed = new Set([...elements.current, ...Array.from(keys, code => controls[code])])
      const bind = (a: DriveKey, b: DriveKey) => Number(pressed.has(a)) - Number(pressed.has(b))
      const motion = { v: bind('forward', 'back') * .8, turn: bind('left', 'right') * .9, lateral: bind('sideLeft', 'sideRight') * .4 }
      const moving = Object.values(motion).some(Boolean)
      if (!moving && !wasMoving) return
      wasMoving = moving
      sending = true
      try {
        const response = await send(motion)
        if (finished) return
        setError(response.status === 409 ? 'Der B2 wird bereits in einem anderen Tab gesteuert.' :
          response.ok ? '' : 'Steuerbefehl abgelehnt.')
      } catch {
        if (!finished) setError('Die Steuerverbindung ist unterbrochen.')
      } finally {
        sending = false
      }
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('keyup', onKey)
    window.addEventListener('blur', release)
    document.addEventListener('visibilitychange', release)
    const timer = window.setInterval(() => void tick(), 90)
    return () => {
      finished = true
      release()
      clearInterval(timer)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('keyup', onKey)
      window.removeEventListener('blur', release)
      document.removeEventListener('visibilitychange', release)
    }
  }, [enabled, client, site])

  return { error: enabled ? error : '', hold }
}

export function scenario(ladder: SimLadder) {
  const labels: Record<string, string> = {
    'ok: inspected this month': 'Prüfplakette gültig', 'inspection overdue': 'Prüfung überfällig',
    'leaning too steep': 'Zu steil angestellt', 'leaning too flat': 'Zu flach angestellt',
    'inspection grid empty': 'Prüfraster leer', 'label dirty': 'Prüfaufkleber verschmutzt',
    'spreader loose': 'Spreizgurt lose', 'standing on a pallet': 'Auf Palette aufgestellt',
    'rail bent': 'Holm verbogen', 'rung missing': 'Sprosse fehlt', 'step missing': 'Stufe fehlt',
    'spreader missing': 'Spreizgurt fehlt', 'foot cap missing': 'Fußkappe fehlt', 'rust on the fittings': 'Rost an Beschlägen',
    'label faces the wall': 'Prüfplakette zeigt zur Wand', 'inspection label missing': 'Prüfplakette fehlt',
    'lying on the floor': 'Leiter liegt auf dem Boden', 'label torn': 'Prüfplakette eingerissen',
  }
  return labels[ladder.state] ?? ladder.state
}

export function outcome(ladder: SimLadder) {
  if (ladder.truth_safe) return { label: 'In Ordnung', css: 'green', color: '#287850' }
  if (ladder.sticker.dirty || ladder.sticker.facing_wall || ladder.sticker.torn) {
    return { label: 'Bitte prüfen', css: 'amber', color: '#a86512' }
  }
  return { label: 'Nicht in Ordnung', css: 'red', color: '#b13d3d' }
}
export const outcomeColor = (ladder: SimLadder) => outcome(ladder).color
export const zone = (room: string) => ({ hall: 'Halle', room_a: 'Raum A', room_b: 'Raum B' }[room] ?? room)
