import * as THREE from "three";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { request } from "./shared";
export async function mount(host, url, stopped, onDistance) {
  const bytes = await (await request(url)).arrayBuffer();
  if (stopped()) return;
  const meshData = new STLLoader().parse(bytes);
  meshData.computeBoundingSphere();
  const { radius, center } = meshData.boundingSphere;
  const span = Math.max(radius, 1);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x171b1b);
  const camera = new THREE.PerspectiveCamera(42, 1, span / 1000, span * 200);
  camera.up.set(0, 0, 1);
  camera.position
    .copy(center)
    .add(new THREE.Vector3(span * 2.4, -span * 2.7, span * 1.9));
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(center);
  const mat = new THREE.MeshNormalMaterial({ flatShading: true });
  const mesh = new THREE.Mesh(meshData, mat);
  scene.add(mesh);
  const grid = new THREE.GridHelper(span * 5, 30, 0xbc5554, 0x535e5b);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(center.x, center.y, 0);
  scene.add(grid);
  host.append(renderer.domElement);
  const draw = () => renderer.render(scene, camera);
  function resize() {
    const w = host.clientWidth,
      h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    draw();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  controls.update();
  controls.addEventListener("change", draw);
  resize();
  const markers = new THREE.Group();
  scene.add(markers);
  const markerShape = new THREE.SphereGeometry(span * 0.018, 12, 8),
    markerMat = new THREE.MeshBasicMaterial({
      color: 0xff6659,
      depthTest: false,
    });
  let measuring = false;
  function selectPoint(e) {
    if (!measuring || e.button !== 0) return;
    const rect = renderer.domElement.getBoundingClientRect();
    const pos = new THREE.Vector2(
      (2 * (e.clientX - rect.left)) / rect.width - 1,
      1 - (2 * (e.clientY - rect.top)) / rect.height,
    );
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pos, camera);
    const hit = ray.intersectObject(mesh)[0];
    if (!hit) return;
    if (markers.children.length === 2) markers.clear();
    const marker = new THREE.Mesh(markerShape, markerMat);
    marker.position.copy(hit.point);
    marker.renderOrder = 10;
    markers.add(marker);
    onDistance(
      markers.children.length === 1
        ? "Select the second point."
        : markers.children[0].position.distanceTo(hit.point).toFixed(2) + " mm",
    );
    draw();
  }
  renderer.domElement.addEventListener("pointerdown", selectPoint);
  return {
    setMeasure(value) {
      measuring = value;
      controls.enabled = !value;
      markers.clear();
      onDistance(value ? "Select two points on the mesh." : "");
      draw();
    },
    dispose() {
      renderer.domElement.removeEventListener("pointerdown", selectPoint);
      markerMat.dispose();
      markerShape.dispose();
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      meshData.dispose();
      mat.dispose();
      grid.dispose();
      renderer.domElement.remove();
    },
  };
}
