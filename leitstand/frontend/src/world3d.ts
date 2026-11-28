import * as T from 'three'
import type { SimGeom, SimSite, Vec3 } from './mujoco'

export const basis = new T.Quaternion().setFromAxisAngle(new T.Vector3(1,0,0), -Math.PI / 2)
export const worldPoint = ([x, y, z]: Vec3) => new T.Vector3(x, z, -y)
const wear = new Set(['alu', 'steel', 'shelf'])

export function createGeoms(records: SimGeom[], site: SimSite, local = false) {
  const group = new T.Group()
  const walls: T.MeshStandardMaterial[] = []
  const loader = new T.TextureLoader()
  const textures = new Map<string, T.Texture>()
  const materials = new Map<string, T.MeshStandardMaterial>()
  const box = new T.BoxGeometry(2, 2, 2)
  const plane = new T.PlaneGeometry(2, 2)
  const cylinder = new T.CylinderGeometry(1, 1, 2, 24)
  cylinder.rotateX(Math.PI / 2)
  const sphere = new T.SphereGeometry(1, 24, 16)

  const material = (geom: SimGeom) => {
    const key = geom.wall ? 'glass' : geom.material + (geom.material === 'robot' ? geom.color.join(',') : '')
    let surface = materials.get(key)
    if (surface) return surface
    const [r, g, b, a] = geom.color
    surface = new T.MeshStandardMaterial({
      color: new T.Color().setRGB(r, g, b, T.SRGBColorSpace),
      roughness: wear.has(geom.material) ? .35 : .81, metalness: wear.has(geom.material) ? .38 : .08,
      transparent: a < 1, opacity: a,
    })
    if (geom.wall) {
      surface.color.set('#93a5ad')
      surface.transparent = true
      surface.opacity = .16
      surface.depthWrite = false
      walls.push(surface)
    } else if (geom.texture && site.textures[geom.texture]) {
      let texture = textures.get(geom.texture)
      if (!texture) {
        texture = loader.load(site.textures[geom.texture], () => {}, undefined, () => {})
        texture.colorSpace = T.SRGBColorSpace
        texture.anisotropy = 8
        if (geom.material === 'floor') {
          texture.wrapS = texture.wrapT = T.RepeatWrapping
          texture.repeat.set((site.bounds[2] - site.bounds[0]) * .25, (site.bounds[3] - site.bounds[1]) * .25)
        }
        textures.set(geom.texture, texture)
      }
      surface.map = texture
    }
    materials.set(key, surface)
    return surface
  }

  for (const geom of records) {
    const [sx, sy, sz] = geom.size
    const isSticker = !!geom.texture && geom.material !== 'floor'
    const shape = isSticker || geom.kind === 'plane' ? plane
      : geom.kind === 'box' ? box : geom.kind === 'cylinder' ? cylinder : sphere
    const mesh = new T.Mesh(shape, material(geom))
    mesh.name = geom.name
    if (geom.kind === 'plane') {
      const [x0, y0, x1, y1] = site.bounds
      mesh.scale.set((x1 - x0) / 2, (y1 - y0) / 2, 1)
    } else if (isSticker) mesh.scale.set(sx, sy, 1)
    else if (geom.kind === 'cylinder') mesh.scale.set(sx, sx, sy)
    else if (geom.kind === 'sphere') mesh.scale.setScalar(sx)
    else mesh.scale.set(sx, sy, sz)
    const rotation = new T.Quaternion(...geom.rotation)
    if (isSticker) {
      const position = new T.Vector3(...geom.position).add(new T.Vector3(0, 0, sz + .00004).applyQuaternion(rotation))
      mesh.position.copy(local ? position : position.applyQuaternion(basis))
    } else mesh.position.copy(local ? new T.Vector3(...geom.position) : worldPoint(geom.position))
    mesh.quaternion.copy(local ? rotation : basis.clone().multiply(rotation))
    mesh.castShadow = !geom.wall && geom.kind !== 'plane' && !isSticker
    mesh.receiveShadow = !geom.wall
    if (geom.wall) {
      mesh.renderOrder = 2
      const outline = new T.LineSegments(new T.EdgesGeometry(box), new T.LineBasicMaterial({
        color: '#778991', transparent: true, opacity: .48, depthWrite: false,
      }))
      outline.renderOrder = 3
      mesh.add(outline)
    }
    group.add(mesh)
  }
  // Accessories are attached inside the original model's MuJoCo-coordinate root.
  return { group, walls }
}

export function limitWalk(x: number, z: number, site: SimSite) {
  const [x0, y0, x1, y1] = site.bounds
  if (x < x0 + .09 || x > x1 - .09 || -z < y0 + .09 || -z > y1 - .09) return false
  return !site.footprints.some(([[cx, cy], [width, depth], degrees]) => {
    const angle = degrees * Math.PI / 180
    const cos = Math.cos(angle), sin = Math.sin(angle)
    const dx = x - cx, dy = -z - cy
    return Math.abs(cos * dx + sin * dy) < width / 2 + .14 &&
      Math.abs(-sin * dx + cos * dy) < depth / 2 + .14
  })
}

export function dispose(root: T.Object3D) {
  const materials = new Set<T.Material>(), geometries = new Set<T.BufferGeometry>(), textures = new Set<T.Texture>()
  root.traverse(object => {
    if (!(object instanceof T.Mesh || object instanceof T.Line)) return
    geometries.add(object.geometry)
    const surfaces = Array.isArray(object.material) ? object.material : [object.material]
    for (const surface of surfaces) {
      materials.add(surface)
      for (const value of Object.values(surface)) if (value instanceof T.Texture) textures.add(value)
    }
  })
  geometries.forEach(geometry => geometry.dispose())
  textures.forEach(texture => texture.dispose())
  materials.forEach(surface => surface.dispose())
}
