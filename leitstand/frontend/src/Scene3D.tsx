import { useEffect, useRef, useState, type CSSProperties } from 'react'
import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { outcome, type SimInspection, type SimPose, type SimSite } from './mujoco'
import { basis, createGeoms, dispose, limitWalk, worldPoint } from './world3d'

export type CameraMode = 'orbit' | 'robot' | 'walk' | 'ladder'
type Props = {
  site: SimSite; livePose: SimPose | null; replay: SimPose[] | null; mode: CameraMode; reset: number;
  walls: number; selected: string | null; driving: boolean; step: string | null;
  inspections: ReadonlyMap<string, SimInspection>; select: (id: string) => void;
  onReplayProgress: (time: number) => void; onReplayEnd: () => void;
}

const up = new T.Vector3(0, 1, 0)
const hipAxis = new T.Vector3(1, 0, 0)
const inverseBasis = basis.clone().invert()
const keysAccepted = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowLeft', 'ArrowDown', 'ArrowRight'])

export default function Scene3D(props: Props) {
  const { site, selected, select, inspections } = props
  const holder = useRef<HTMLDivElement>(null)
  const labels = useRef(new Map<string, HTMLElement>())
  const bot = useRef<HTMLDivElement>(null)
  const latest = useRef(props)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  latest.current = props

  useEffect(() => {
    const host = holder.current
    if (!host) return
    let renderer: T.WebGLRenderer
    try { renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' }) }
    catch { setError('Diese Ansicht benötigt WebGL.'); return }
    renderer.domElement.tabIndex = 0
    renderer.domElement.setAttribute('aria-label', 'MuJoCo-Szene in 3D')
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.7))
    renderer.toneMapping = T.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.23
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = T.PCFShadowMap
    host.prepend(renderer.domElement)

    const scene = new T.Scene()
    const [x0, y0, x1, y1] = site.bounds
    const center = worldPoint([(x0 + x1) / 2, (y0 + y1) / 2, .42])
    const span = Math.max(x1 - x0, y1 - y0)
    scene.add(new T.HemisphereLight('#f3f7fa', '#b7b2a9', 1.9))
    const sun = new T.DirectionalLight('#fff5e7', 2.2)
    sun.position.copy(center).add(new T.Vector3(-9, 17, 11))
    sun.target.position.copy(center)
    sun.castShadow = true
    sun.shadow.mapSize.set(2048, 2048)
    Object.assign(sun.shadow.camera, { left: -12, right: 12, top: 12, bottom: -12, near: .1, far: 43 })
    sun.shadow.camera.updateProjectionMatrix()
    sun.shadow.normalBias = .023
    scene.add(sun, sun.target)
    const rim = new T.DirectionalLight('#eef4fa', .55)
    rim.position.set(x1, 5, -y1)
    scene.add(rim)
    const backing = new T.Mesh(new T.BoxGeometry(x1 - x0 + .09, .25, y1 - y0 + .09),
      new T.MeshStandardMaterial({ color: '#7e8990', roughness: .75 }))
    backing.position.copy(center).setY(-.128)
    scene.add(backing)
    const grid = new T.GridHelper(60, 60, '#acb6bc', '#bec7cc')
    grid.position.copy(center).setY(-.263)
    grid.material.transparent = true
    grid.material.opacity = .34
    scene.add(grid)

    const world = createGeoms(site.geoms, site)
    scene.add(world.group)
    const mark = (radius: number, color: string) => {
      const ring = new T.Mesh(new T.RingGeometry(radius - .022, radius, 72),
        new T.MeshBasicMaterial({ color, side: T.DoubleSide, transparent: true, opacity: .77 }))
      ring.rotation.x = -Math.PI / 2
      ring.position.y = .016
      return ring
    }
    const robot = new T.Group()
    robot.add(mark(.67, '#586a75'))
    const body = new T.Group()
    robot.add(body)
    scene.add(robot)
    const ladderRings = site.ladders.map(ladder => {
      const ring = mark(.47, outcome().color)
      ring.position.copy(worldPoint([...ladder.position_map, .012 + ladder.base_height_m]))
      scene.add(ring)
      return ring
    })
    const trail = new T.Line(new T.BufferGeometry(), new T.LineDashedMaterial({
      color: '#344f61', gapSize: .12, dashSize: .2, transparent: true, opacity: .8,
    }))
    scene.add(trail)
    let route: SimPose[] | null | undefined
    const replayPoints = (poses: SimPose[] | null) => {
      trail.geometry.dispose()
      trail.geometry = new T.BufferGeometry().setFromPoints((poses ?? []).map(pose =>
        worldPoint([pose.position[0], pose.position[1], .032])))
      trail.computeLineDistances()
    }

    let alive = true
    const rest: { object: T.Object3D; rotation: T.Quaternion }[] = []
    void new GLTFLoader().loadAsync('/models/unitree-b2.glb').then(({ scene: model }) => {
      if (!alive) { dispose(model); return }
      model.traverse(object => {
        if (object instanceof T.Mesh) object.castShadow = true
        if (/^(FL|FR|RL|RR)_(hip|thigh|calf)$/.test(object.name)) {
          rest.push({ object, rotation: object.quaternion.clone() })
        }
      })
      const base = model.getObjectByName('base_link')
      if (!base) { dispose(model); setError('Im B2-Modell fehlt der Roboterbezug.'); return }
      base.position.set(0, 0, 0)
      base.add(createGeoms(site.accessories, site, true).group)
      body.add(model)
      setReady(true)
    }).catch(() => { if (alive) setError('Das B2-Modell konnte nicht geladen werden.') })

    const camera = new T.PerspectiveCamera(42, 1, .045, 130)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = true
    controls.dampingFactor = .09
    controls.minDistance = .88
    controls.maxDistance = 54
    controls.maxPolarAngle = Math.PI * .49
    const size = { x: 0, y: 0 }
    const resize = new ResizeObserver(() => {
      size.x = host.clientWidth
      size.y = host.clientHeight
      if (!size.x || !size.y) return
      camera.aspect = size.x / size.y
      camera.updateProjectionMatrix()
      renderer.setSize(size.x, size.y)
    })
    resize.observe(host)

    const keys = new Set<string>()
    let pointer: { id: number; x: number; y: number } | null = null
    let yaw = 0
    let pitch = -.08
    let mode: CameraMode | undefined
    let reset = -1
    const clear = () => { keys.clear(); pointer = null }
    const look = () => camera.rotation.set(pitch, -yaw, 0, 'YXZ')
    const key = (event: KeyboardEvent) => {
      if (latest.current.mode !== 'walk' || latest.current.driving || !keysAccepted.has(event.code)) return
      if (event.type === 'keyup') { keys.delete(event.code); return }
      if (document.activeElement !== renderer.domElement) return
      event.preventDefault()
      keys.add(event.code)
    }
    const startDrag = (event: PointerEvent) => {
      if (event.button !== 0) return
      renderer.domElement.focus({ preventScroll: true })
      if (latest.current.mode !== 'walk') return
      renderer.domElement.setPointerCapture(event.pointerId)
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY }
    }
    const drag = (event: PointerEvent) => {
      if (!pointer || pointer.id !== event.pointerId) return
      yaw += (event.clientX - pointer.x) * .004
      pitch = T.MathUtils.clamp(pitch - (event.clientY - pointer.y) * .004, -1.25, 1.25)
      pointer.x = event.clientX
      pointer.y = event.clientY
      look()
    }
    window.addEventListener('keydown', key)
    window.addEventListener('keyup', key)
    window.addEventListener('blur', clear)
    renderer.domElement.addEventListener('pointerdown', startDrag)
    renderer.domElement.addEventListener('pointermove', drag)
    renderer.domElement.addEventListener('lostpointercapture', clear)

    const selectCamera = (next: Props, pose: SimPose) => {
      clear()
      mode = next.mode
      reset = next.reset
      controls.enabled = mode !== 'walk'
      if (mode === 'walk') {
        camera.position.copy(worldPoint([site.start.position[0], site.start.position[1], 1.63]))
        yaw = Math.atan2(center.x - camera.position.x, -(center.z - camera.position.z))
        pitch = -.06
        look()
        renderer.domElement.focus({ preventScroll: true })
        return
      }
      const ladder = mode === 'ladder' && site.ladders.find(entry => entry.ladder_id === next.selected)
      const scale = Math.max(1, 1.37 / Math.max(camera.aspect, .65))
      if (mode === 'robot') {
        controls.target.copy(robot.position).setY(.54)
        camera.position.copy(controls.target).add(new T.Vector3(2.12, 1.23, 2.48)
          .applyAxisAngle(up, pose.yaw).multiplyScalar(Math.max(1, scale * .78)))
      } else if (ladder) {
        const geom = site.geoms.find(g => g.name.startsWith(ladder.ladder_id + '/'))
        const h = ladder.label_point[2] / 2
        controls.target.copy(worldPoint([...ladder.position_map, h]))
        const bearing = geom ? new T.Vector3(1,0,0).applyQuaternion(new T.Quaternion(...geom.rotation)).applyQuaternion(basis) : new T.Vector3(1,0,1)
        bearing.y = 0
        if (bearing.lengthSq() < .005) bearing.set(1,0,1)
        camera.position.copy(controls.target).add(bearing.normalize().applyAxisAngle(up, .5).multiplyScalar(3.7 * scale)).y += 1.55
      } else {
        controls.target.copy(center)
        camera.position.copy(center).add(new T.Vector3(.57, .83, .65).multiplyScalar(span * scale))
      }
      controls.update()
    }

    const projected = new T.Vector3()
    const direction = new T.Vector3()
    const side = new T.Vector3()
    const oldPosition = new T.Vector3()
    const targetRotation = new T.Quaternion()
    const jointRotation = new T.Quaternion()
    const p = new T.Vector3()
    const q = new T.Quaternion()
    function place(label: HTMLElement | null | undefined, point: T.Vector3) {
      if (!label) return
      projected.copy(point).project(camera)
      const shown = projected.z >= -1 && projected.z < 1 && Math.abs(projected.x) < .96 && Math.abs(projected.y) < .9
      label.style.visibility = shown ? 'visible' : 'hidden'
      if (!shown) return
      label.style.left = `${(projected.x / 2 + .5) * size.x}px`
      label.style.top = `${(.5 - projected.y / 2) * size.y}px`
    }

    let lastTime = performance.now()
    let index = 0
    let replayTime = 0
    let lastProgress = -1
    let raf = 0
    function tick(now: number) {
      raf = requestAnimationFrame(tick)
      const next = latest.current
      const dt = Math.min((now - lastTime) / 1000, .11)
      lastTime = now
      let pose = next.livePose ?? site.start
      let after = pose
      let fraction = 0
      if (route !== next.replay) {
        route = next.replay
        replayPoints(route)
        index = 0
        replayTime = route?.[0]?.t ?? 0
        lastProgress = -1
      }
      if (route?.length) {
        const end = route[route.length - 1].t
        replayTime += dt * Math.max(2, (end - route[0].t) / 36)
        while (index < route.length - 2 && route[index + 1].t < replayTime) index++
        pose = route[index]
        after = route[index + 1] ?? pose
        fraction = T.MathUtils.clamp((replayTime - pose.t) / (after.t - pose.t || 1), 0, 1)
        if (Math.floor(replayTime) !== lastProgress) {
          lastProgress = Math.floor(replayTime)
          next.onReplayProgress(replayTime)
        }
        if (replayTime >= end) next.onReplayEnd()
      }
      p.copy(worldPoint(pose.position)).lerp(worldPoint(after.position), fraction)
      targetRotation.copy(basis).multiply(q.set(...pose.rotation).slerp(new T.Quaternion(...after.rotation), fraction)).multiply(inverseBasis)
      oldPosition.copy(robot.position)
      const ease = mode === undefined ? 1 : 1 - Math.exp(-17 * dt)
      robot.position.lerp(direction.set(p.x, 0, p.z), ease)
      body.position.y = T.MathUtils.lerp(body.position.y, p.y, ease)
      body.quaternion.slerp(targetRotation, ease)
      for (const { object, rotation } of rest) {
        const a = pose.joints[object.name] ?? 0, b = after.joints[object.name] ?? a
        object.quaternion.copy(rotation).multiply(jointRotation.setFromAxisAngle(object.name.endsWith('hip') ? hipAxis : up, T.MathUtils.lerp(a, b, fraction)))
      }
      for (const wall of world.walls) {
        wall.opacity = next.walls / 100
        wall.visible = next.walls > 0
      }
      ladderRings.forEach((ring, i) => {
        const id = site.ladders[i].ladder_id
        ring.material.opacity = next.selected === id ? 1 : .57
        ring.material.color.set(outcome(next.inspections.get(id)).color)
      })

      if (mode !== next.mode || reset !== next.reset) {
        selectCamera(next, pose)
        oldPosition.copy(robot.position)
      }
      if (mode === 'robot') {
        direction.copy(robot.position).sub(oldPosition)
        controls.target.add(direction)
        camera.position.add(direction)
      }
      if (mode === 'walk') {
        const pressed = (a: string, b: string) => next.step === a || keys.has(a) || keys.has(b)
        const f = Number(pressed('KeyW','ArrowUp')) - Number(pressed('KeyS','ArrowDown'))
        const s = Number(pressed('KeyD','ArrowRight')) - Number(pressed('KeyA','ArrowLeft'))
        if (f || s) {
          camera.getWorldDirection(direction)
          direction.y = 0
          direction.normalize()
          side.crossVectors(direction, up)
          direction.multiplyScalar(f).addScaledVector(side, s).normalize().multiplyScalar(2.15 * dt)
          const at = camera.position
          if (limitWalk(at.x + direction.x, at.z, site)) at.x += direction.x
          if (limitWalk(at.x, at.z + direction.z, site)) at.z += direction.z
        }
      } else controls.update()

      renderer.render(scene, camera)
      for (const ladder of site.ladders) place(labels.current.get(ladder.ladder_id), worldPoint(ladder.label_point))
      place(bot.current, p.copy(robot.position).setY(1.04))
    }
    raf = requestAnimationFrame(tick)
    return () => {
      alive = false
      cancelAnimationFrame(raf)
      resize.disconnect()
      window.removeEventListener('keydown', key)
      window.removeEventListener('keyup', key)
      window.removeEventListener('blur', clear)
      controls.dispose()
      dispose(scene)
      renderer.dispose()
      renderer.forceContextLoss()
      renderer.domElement.remove()
    }
  }, [site])

  return <div className="three-surface" ref={holder}>
    {site.ladders.map(ladder =>
      <button className={`three-label ${selected === ladder.ladder_id ? 'active' : ''}`}
        title={outcome(inspections.get(ladder.ladder_id)).label} aria-label={`Leiter ${ladder.ladder_id} ansehen`}
        style={{ '--marker-color': outcome(inspections.get(ladder.ladder_id)).color } as CSSProperties}
        key={ladder.ladder_id} ref={element => {
          if (element) labels.current.set(ladder.ladder_id, element)
          else labels.current.delete(ladder.ladder_id)
        }} onClick={() => select(ladder.ladder_id)}><span><i />{ladder.ladder_id}</span></button>)}
    <div className="three-bot-label" ref={bot}><span><i /> UNITREE B2</span></div>
    {!ready && !error && <div className="three-error" role="status">Unitree B2 wird geladen …</div>}
    {error && <div className="three-error" role="status">{error}</div>}
  </div>
}
