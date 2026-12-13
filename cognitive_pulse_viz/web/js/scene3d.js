/**
 * scene3d.js — Three.js scene, bloom postprocessing, pure-MIT procedural dual-hemisphere
 * neural shell (default, zero third-party mesh assets), plus optional BYO local OBJ loader.
 *
 * Derived from digin1/brain-threejs (MIT).
 */

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';

export function rasToWorldMatrix(center = new THREE.Vector3(0, -10, 4)) {
    const m = new THREE.Matrix4();
    m.set(
        -1, 0, 0, 0,
         0, 0, 1, 0,
         0, 1, 0, 0,
         0, 0, 0, 1
    );
    const t = new THREE.Matrix4().makeTranslation(-center.x, -center.y, -center.z);
    return m.multiply(t);
}

/**
 * Pure-MIT procedural dual-hemisphere cortical shell geometry.
 * Generates smooth left/right ellipsoidal lobes with subtle gyral ripples,
 * medial flattening, a corpus callosum bridge, and an ambient point cloud.
 */
function buildHemisphereGeometry(sideSign) {
    const geo = new THREE.IcosahedronGeometry(1, 4);
    const pos = geo.attributes.position;
    const v = new THREE.Vector3();

    for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i);
        const nx = v.x;
        const ny = v.y;
        const nz = v.z;

        // Organic cortical folds (deterministic trigonometric sulci/gyri relief)
        const fold =
            0.032 * Math.sin(nx * 7.2 + ny * 5.4) * Math.cos(nz * 6.3) +
            0.018 * Math.sin(ny * 11.0 - nz * 9.5);
        const r = 1.0 + fold;

        // Elongate anterior-posterior (RAS y) and gently arch superiorly (RAS z)
        let x = nx * 36.5 * r;
        let y = ny * 76.0 * r - 10.0;
        let z = nz * 52.0 * r + 8.0;

        // Flatten the medial longitudinal fissure wall facing x = 0
        if (sideSign < 0 && x > 0) x *= 0.42;
        if (sideSign > 0 && x < 0) x *= 0.42;

        // Subtle frontal taper and occipital fullness
        const taper = 1.0 - 0.14 * Math.max(0, ny);
        x *= taper;
        z *= 1.0 - 0.08 * Math.max(0, ny) - 0.12 * Math.max(0, -nz);

        // Shift into left (-x) or right (+x) hemisphere with natural longitudinal fissure
        x += sideSign * 24.5;

        pos.setXYZ(i, x, y, z);
    }

    geo.computeVertexNormals();
    geo.computeBoundingBox();
    return geo;
}

export class Scene3D {
    constructor(container) {
        this.container = container;
        this.shellVisible = true;
        this.shellMode = 'procedural';
        this.shellGroup = new THREE.Group();
        this.shellGroup.matrixAutoUpdate = false;

        this.scene = new THREE.Scene();
        this.scene.background = new THREE.Color(0x06080f);
        this.scene.fog = new THREE.FogExp2(0x06080f, 0.0014);

        const w = container.clientWidth || window.innerWidth;
        const h = container.clientHeight || window.innerHeight;

        this.camera = new THREE.PerspectiveCamera(38, w / h, 1, 4000);
        this.camera.position.set(54, 82, 275);
        this.camera.up.set(0, 1, 0);

        this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
        this.renderer.setSize(w, h);
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.08;
        container.appendChild(this.renderer.domElement);

        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.06;
        this.controls.rotateSpeed = 0.55;
        this.controls.zoomSpeed = 0.8;
        this.controls.minDistance = 80;
        this.controls.maxDistance = 860;
        this.controls.autoRotateSpeed = 0.45;

        this.composer = new EffectComposer(this.renderer);
        this.composer.addPass(new RenderPass(this.scene, this.camera));
        this.bloom = new UnrealBloomPass(new THREE.Vector2(w, h), 0.42, 0.62, 0.36);
        this.composer.addPass(this.bloom);

        this.scene.add(new THREE.AmbientLight(0x88a4cc, 1.15));
        const key = new THREE.DirectionalLight(0xc8e0ff, 1.35);
        key.position.set(140, 180, 220);
        this.scene.add(key);
        const rim = new THREE.DirectionalLight(0x3b82f6, 0.8);
        rim.position.set(-180, -120, -160);
        this.scene.add(rim);

        this.scene.add(this.shellGroup);
        window.addEventListener('resize', () => this.resize());
    }

    resize() {
        const w = this.container.clientWidth || window.innerWidth;
        const h = this.container.clientHeight || window.innerHeight;
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(w, h);
        this.composer.setSize(w, h);
        this.bloom.setSize(w, h);
    }

    _clearShell() {
        while (this.shellGroup.children.length > 0) {
            const child = this.shellGroup.children.pop();
            if (child.geometry) child.geometry.dispose();
            if (child.material) {
                if (Array.isArray(child.material)) child.material.forEach((m) => m.dispose());
                else child.material.dispose();
            }
        }
    }

    /** Load either server-configured BYO OBJ meshes or the pure-MIT procedural shell. */
    async loadShell(onProgress = () => {}) {
        try {
            const res = await fetch('/api/mesh/manifest');
            if (res.ok) {
                const manifest = await res.json();
                if (manifest.mode === 'byo_obj' && Array.isArray(manifest.files) && manifest.files.length > 0) {
                    return await this.loadObjUrls(manifest.files, onProgress);
                }
            }
        } catch {
            // Fall through to pure-MIT procedural shell
        }
        return this.loadProceduralShell(onProgress);
    }

    loadProceduralShell(onProgress = () => {}) {
        const t0 = performance.now();
        this._clearShell();
        const box = new THREE.Box3();
        let verts = 0;

        const solidMat = new THREE.MeshPhongMaterial({
            color: 0x162c4d,
            transparent: true,
            opacity: 0.11,
            depthWrite: false,
            side: THREE.DoubleSide,
            shininess: 18,
        });
        const wireMat = new THREE.MeshBasicMaterial({
            color: 0x3b82c4,
            wireframe: true,
            transparent: true,
            opacity: 0.14,
            depthWrite: false,
        });
        const pointMat = new THREE.PointsMaterial({
            color: 0x67d8ff,
            size: 1.45,
            transparent: true,
            opacity: 0.24,
            blending: THREE.AdditiveBlending,
            depthWrite: false,
        });

        for (const side of [-1, 1]) {
            const geo = buildHemisphereGeometry(side);
            verts += geo.attributes.position.count;
            box.union(geo.boundingBox);

            this.shellGroup.add(new THREE.Mesh(geo, solidMat.clone()));
            this.shellGroup.add(new THREE.Mesh(geo, wireMat.clone()));
            this.shellGroup.add(new THREE.Points(geo, pointMat.clone()));
        }

        // Translucent corpus callosum bridge connecting the two hemispheres
        const bridgePts = [];
        for (let i = 0; i <= 24; i++) {
            const t = i / 24;
            const x = -22 + t * 44;
            const y = -8 + Math.sin(t * Math.PI) * 16;
            const z = 4 + Math.sin(t * Math.PI) * 10;
            bridgePts.push(new THREE.Vector3(x, y, z));
        }
        const bridgeGeo = new THREE.BufferGeometry().setFromPoints(bridgePts);
        const bridgeLine = new THREE.Line(
            bridgeGeo,
            new THREE.LineBasicMaterial({
                color: 0x58a6ff,
                transparent: true,
                opacity: 0.25,
                blending: THREE.AdditiveBlending,
                depthWrite: false,
            })
        );
        this.shellGroup.add(bridgeLine);

        const center = box.getCenter(new THREE.Vector3());
        const size = box.getSize(new THREE.Vector3());
        const matrix = rasToWorldMatrix(center);
        this.shellGroup.matrix.copy(matrix);
        this.shellGroup.matrixWorldNeedsUpdate = true;
        this.shellMode = 'procedural';
        this.matrix = matrix;

        const ms = Math.max(1, Math.round(performance.now() - t0));
        onProgress(1, `MIT 程序化双半球壳就绪 · ${verts.toLocaleString()} 顶点 (${ms} ms)`);
        return { mode: 'procedural', matrix, verts, ms, centerRas: center, sizeRas: size };
    }

    async loadObjUrls(files, onProgress = () => {}) {
        const texts = [];
        for (let i = 0; i < files.length; i++) {
            const f = files[i];
            onProgress((i / files.length) * 0.85, `载入本地 OBJ：${f.label || f.name}…`);
            const res = await fetch(f.url);
            if (!res.ok) throw new Error(`HTTP ${res.status} for ${f.url}`);
            texts.push({ name: f.name || f.label, text: await res.text() });
        }
        return this.loadObjTexts(texts, onProgress);
    }

    async loadCustomObjFiles(fileList, onProgress = () => {}) {
        const texts = [];
        const list = Array.from(fileList || []).filter((f) => f.name.toLowerCase().endsWith('.obj'));
        if (!list.length) throw new Error('请选择至少一个 .obj 网格文件');
        for (let i = 0; i < list.length; i++) {
            onProgress((i / list.length) * 0.85, `解析本地 OBJ：${list[i].name}…`);
            texts.push({ name: list[i].name, text: await list[i].text() });
        }
        return this.loadObjTexts(texts, onProgress);
    }

    loadObjTexts(entries, onProgress = () => {}) {
        const t0 = performance.now();
        this._clearShell();
        const loader = new OBJLoader();
        const box = new THREE.Box3();
        let verts = 0;

        for (const item of entries) {
            const obj = loader.parse(item.text);
            obj.traverse((child) => {
                if (child.isMesh && child.geometry?.attributes?.position) {
                    verts += child.geometry.attributes.position.count;
                    child.geometry.computeBoundingBox();
                    box.union(child.geometry.boundingBox.clone().applyMatrix4(child.matrixWorld));

                    const solid = new THREE.MeshPhongMaterial({
                        color: 0x1b3358,
                        transparent: true,
                        opacity: 0.06,
                        depthWrite: false,
                        side: THREE.DoubleSide,
                        shininess: 14,
                    });
                    const wire = new THREE.MeshBasicMaterial({
                        color: 0x2b6fa8,
                        wireframe: true,
                        transparent: true,
                        opacity: 0.09,
                        depthWrite: false,
                    });
                    const wireMesh = new THREE.Mesh(child.geometry, wire);
                    wireMesh.position.copy(child.position);
                    wireMesh.rotation.copy(child.rotation);
                    wireMesh.scale.copy(child.scale);
                    child.material = solid;
                    this.shellGroup.add(child);
                    this.shellGroup.add(wireMesh);
                }
            });
        }

        if (verts === 0) {
            return this.loadProceduralShell(onProgress);
        }

        const center = box.getCenter(new THREE.Vector3());
        const size = box.getSize(new THREE.Vector3());
        const matrix = rasToWorldMatrix(center);
        this.shellGroup.matrix.copy(matrix);
        this.shellGroup.matrixWorldNeedsUpdate = true;
        this.shellMode = 'byo_obj';
        this.matrix = matrix;

        const ms = Math.max(1, Math.round(performance.now() - t0));
        onProgress(1, `本地 OBJ 网格就绪 · ${verts.toLocaleString()} 顶点 (${ms} ms)`);
        return { mode: 'byo_obj', matrix, verts, ms, centerRas: center, sizeRas: size };
    }

    setShellVisible(v) {
        this.shellVisible = v;
        this.shellGroup.visible = v;
    }

    setAutoRotate(v) {
        this.controls.autoRotate = v;
    }

    setBloom(strength) {
        this.bloom.strength = strength;
    }

    resetView() {
        this.camera.position.set(54, 82, 275);
        this.controls.target.set(0, 0, 0);
        this.controls.update();
    }

    render() {
        this.controls.update();
        this.composer.render();
    }
}
