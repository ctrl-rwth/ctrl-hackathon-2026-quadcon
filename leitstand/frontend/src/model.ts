export type Status = 'OK' | 'PLEASE_CHECK' | 'NOT_OK' | 'NOT_INSPECTED'
export type Source = 'real' | 'simulated'
export type Pose = { x: number; y: number; yaw: number }
export type User = { name: string; role: 'VIEWER' | 'MANAGER' }
export type Ladder = {
  ladderId: string; status: Status; source: Source; ladderType?: string | null;
  pose?: Pose | null; zone?: string | null; lastInspectionId?: string | null;
  lastInspectedAt?: string | null; firstReason?: string | null; acknowledged?: boolean
}
export type Robot = {
  connected: boolean; source: Source; batteryPercent?: number | null; localizationQuality?: number | null;
  pose?: Pose | null; plannedPath?: Pose[]; safetyLevel?: string | null; emergencyStopActive?: boolean
}
export type Patrol = {
  id: string; state: string; source: Source; phase?: string; startedAt?: string; endedAt?: string;
  laddersFound?: number; laddersInspected?: number; track?: Pose[]
}
export type Snapshot = {
  lastEventId: number; demoMode: boolean; publicDemo?: boolean; location: string; robot: Robot; patrol: Patrol | null;
  lastCompletedPatrol?: Patrol | null; ladders: Ladder[]; user: User | null
}
export type MapMeta = {
  resolution: number; origin: [number, number, number]; width: number; height: number; imageUrl: string; source: Source
}
export type Audit = { id: number; at: string; user: string; action: string; detail?: string }
export type Evidence = { id: string; type: string; url: string; role?: string; source: Source }
export type Inspection = {
  id: string; ladderId: string; verdict: Exclude<Status, 'NOT_INSPECTED'>; receivedAt: string;
  inspectedAt?: string; source: Source; reasons: string[]; openItems: string[]; nextInspection?: string;
  items: { id: string; number: string; label: string; section: string; status: string; remark?: string; confidence?: number }[];
  label?: Record<string, unknown>; measurements?: Record<string, unknown>; evidence: Evidence[]; pdfUrl?: string
}
export type Detail = Ladder & { history: Inspection[]; latest: Inspection | null; audit: Audit[] }
export type FeedEvent = { id: number; type: string; at: string; source: Source; data: Record<string, unknown> }
export type Preflight = { ok: boolean; checks: { id: string; ok: boolean; detail: string }[] }

export const statusText: Record<Status, string> = {
  OK: 'In Ordnung', PLEASE_CHECK: 'Bitte prüfen', NOT_OK: 'Nicht in Ordnung', NOT_INSPECTED: 'Ungeprüft',
}
export const statusClass: Record<Status, string> = {
  OK: 'green', PLEASE_CHECK: 'amber', NOT_OK: 'red', NOT_INSPECTED: 'muted',
}
export const statusIcon = { OK: '✓', PLEASE_CHECK: '!', NOT_OK: '×', NOT_INSPECTED: '·' }
const ladderTypes: Record<string, string> = {
  LEANING_LADDER: 'Anlegeleiter', STEPLADDER: 'Stehleiter', MULTIPURPOSE_LADDER: 'Mehrzweckleiter',
  TELESCOPIC_LADDER: 'Teleskopleiter', PLATFORM_LADDER: 'Podestleiter', EXTENSION_LADDER: 'Schiebeleiter',
}
export const ladderType = (value?: string | null) => value ? ladderTypes[value] ?? value : 'Typ unbekannt'
export const patrolText: Record<string, string> = {
  IDLE: 'Bereit', PREFLIGHT: 'Startprüfung', STARTING: 'Startet', RUNNING: 'Läuft', PAUSED: 'Pausiert',
  RETURNING: 'Kehrt zurück', COMPLETED: 'Abgeschlossen', ABORTED: 'Abgebrochen',
  EMERGENCY_STOPPED: 'Notaus aktiv', ERROR: 'Fehler',
}
export const activePatrol = (patrol: Patrol | null | undefined) =>
  !!patrol && ['PREFLIGHT', 'STARTING', 'RUNNING', 'PAUSED', 'RETURNING'].includes(patrol.state)
const clock = new Intl.DateTimeFormat('de-DE', { timeStyle: 'short', timeZone: 'Europe/Berlin' })
const date = new Intl.DateTimeFormat('de-DE', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Berlin' })
export const timeText = (at?: string | null, withDate = false) => {
  if (!at || !Number.isFinite(Date.parse(at))) return '—'
  return (withDate ? date : clock).format(new Date(at))
}
