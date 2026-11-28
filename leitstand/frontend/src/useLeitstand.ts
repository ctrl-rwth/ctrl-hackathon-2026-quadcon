import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, apiUrl, hasBackend, readOnly } from './api'
import data from './demo.json'
import type { Detail, FeedEvent, MapMeta, Robot, Snapshot } from './model'

const offline = data as unknown as { state: Snapshot; map: MapMeta; details: Record<string, Omit<Detail, 'latest'>> }
export const demo = {
  ...offline,
  details: Object.fromEntries(Object.entries(offline.details).map(([id, detail]) =>
    [id, { ...detail, latest: detail.history[0] ?? null }])) as Record<string, Detail>,
}
const feedTypes = [
  'ladder.detected', 'inspection.started', 'inspection.completed', 'alert.raised', 'patrol.state',
  'connection.lost', 'connection.restored', 'audit.created',
]
const refreshTypes = [...feedTypes, 'snapshot.required', 'robot.status', 'patrol.progress']

export function useLeitstand() {
  const [live, setLive] = useState<Snapshot | null>(null)
  const [map, setMap] = useState<MapMeta | null>(null)
  const [events, setEvents] = useState<FeedEvent[]>([])
  const [streaming, setStreaming] = useState(false)
  const [issue, setIssue] = useState<'loading' | 'login' | 'offline' | null>(hasBackend ? 'loading' : 'offline')
  const [epoch, setEpoch] = useState(0)
  const [detailVersion, setDetailVersion] = useState(0)
  const refreshRef = useRef<() => void>(() => {})
  const refresh = useCallback(() => refreshRef.current(), [])
  const reconnect = useCallback(() => {
    setLive(null)
    setEvents([])
    setEpoch(value => value + 1)
  }, [])

  useEffect(() => {
    if (!hasBackend) return
    let disposed = false
    let pending = false
    let refreshAgain = false
    let stream: EventSource | undefined
    let timer: number | undefined
    let mapLoaded = false
    let lastEventId = 0
    let lastSeen = 0
    const stopStream = () => {
      stream?.close()
      stream = undefined
      setStreaming(false)
    }
    const schedule = () => {
      if (disposed || timer !== undefined) return
      timer = window.setTimeout(() => {
        timer = undefined
        void load()
      }, 250)
    }
    const load = async () => {
      if (disposed) return
      if (pending) {
        refreshAgain = true
        return
      }
      pending = true
      try {
        const snapshot = await api<Snapshot>('/api/state')
        if (disposed) return
        if (readOnly && (!snapshot.publicDemo || !snapshot.demoMode || snapshot.robot.source !== 'simulated' ||
            snapshot.ladders.some(ladder => ladder.source !== 'simulated'))) {
          throw new Error('Der öffentliche Leitstand benötigt einen Simulator.')
        }
        setLive(snapshot)
        setIssue(null)
        if (!mapLoaded) {
          mapLoaded = true
          void api<MapMeta>('/api/map').then(meta => {
            if (!disposed && (!readOnly || meta.source === 'simulated')) setMap(meta)
          }).catch(() => { if (!disposed) mapLoaded = false })
        }
        if (snapshot.lastEventId < lastEventId) {
          stopStream()
          lastSeen = 0
          setEvents([])
        }
        lastEventId = snapshot.lastEventId
        if (!stream) {
          stream = new EventSource(apiUrl(`/api/events?lastEventId=${lastEventId}`))
          stream.onopen = () => { setStreaming(true); schedule() }
          stream.onerror = () => { setStreaming(false); schedule() }
          for (const type of refreshTypes) {
            stream.addEventListener(type, (message: MessageEvent<string>) => {
              try {
                const event = JSON.parse(message.data) as FeedEvent
                if (type === 'robot.status') {
                  if (!readOnly || event.source === 'simulated') {
                    const robot = event.data as Robot
                    setLive(previous => previous && { ...previous, robot })
                  }
                  return
                }
                if (feedTypes.includes(type) && event.id > lastSeen && (!readOnly || event.source === 'simulated')) {
                  lastSeen = event.id
                  setEvents(previous => [event, ...previous].slice(0, 40))
                  if (['ladder.detected', 'audit.created', 'inspection.completed'].includes(type)) {
                    setDetailVersion(value => value + 1)
                  }
                }
              } catch {
                // A new snapshot also recovers from an unreadable event.
              }
              schedule()
            })
          }
        }
      } catch (error) {
        if (disposed) return
        stopStream()
        mapLoaded = false
        setMap(null)
        setLive(null)
        setEvents([])
        lastSeen = 0
        setIssue(!readOnly && error instanceof ApiError && error.status === 401 ? 'login' : 'offline')
      } finally {
        pending = false
        if (refreshAgain) { refreshAgain = false; schedule() }
      }
    }
    refreshRef.current = schedule
    void load()
    const polling = window.setInterval(() => void load(), 7000)
    return () => {
      disposed = true
      clearInterval(polling)
      clearTimeout(timer)
      stream?.close()
      setStreaming(false)
      setMap(null)
      refreshRef.current = () => {}
    }
  }, [epoch])

  return { live, state: live ?? demo.state, map: live ? map : demo.map, issue, streaming, events, refresh, reconnect, detailVersion }
}
