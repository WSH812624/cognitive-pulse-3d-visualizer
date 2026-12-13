# Third-Party Notices & License Boundary

`cognitive-pulse-3d-visualizer` is distributed as a **100% MIT-licensed** openJiuwen plugin.
Every source file and bundled asset inside this package is MIT-compatible.

---

## 1. Bundled / Derived MIT Components

### 1.1 NeuroSphere (`digin1/brain-threejs`)
- **Upstream**: https://github.com/digin1/brain-threejs
- **License**: MIT License
- **Usage**: The 3D activity propagation engine concept, bloom scene setup, and RAS-to-world camera framing in `cognitive_pulse_viz/web/js/` are derived from and refactored atop `digin1/brain-threejs` for agent cognitive-state visualization.

### 1.2 Three.js (`mrdoob/three.js` r160)
- **Upstream**: https://github.com/mrdoob/three.js
- **License**: MIT License (Copyright © 2010–2024 three.js authors)
- **Bundled files** (in `cognitive_pulse_viz/web/vendor/three/`):
  - `build/three.module.js`
  - `examples/jsm/controls/OrbitControls.js`
  - `examples/jsm/loaders/OBJLoader.js`
  - `examples/jsm/postprocessing/{EffectComposer,MaskPass,Pass,RenderPass,ShaderPass,UnrealBloomPass}.js`
  - `examples/jsm/shaders/{CopyShader,LuminosityHighPassShader}.js`
- Bundled locally so the 3D visualizer runs completely offline without external CDN calls.

---

## 2. Optional User-Supplied Anatomical Meshes (NOT Bundled)

This package intentionally **does NOT bundle** any third-party anatomical `.obj` meshes (such as Brainder's FreeSurfer pial surfaces, which are licensed under **CC BY-SA 3.0**, or Allen Institute CCFv3 mouse meshes).

- By default, the visualizer renders a **100% MIT procedural dual-hemisphere neural shell** (geodesic translucent cortex wireframe + cortical point cloud + corpus callosum bridge) generated purely in JavaScript (`scene3d.js`).
- If you want to load high-resolution anatomical `.obj` surfaces locally on your own machine, you may supply them at runtime via:
  - CLI: `cognitive-pulse-viz --mesh-dir /path/to/your/obj_folder` (expects `lh.pial.obj` and `rh.pial.obj`), or
  - Browser UI: drag-and-drop or click **"载入本地 OBJ / Load Local OBJ"** in the control panel.
- If you choose to download and use Anderson Winkler's Brainder human pial meshes (`https://brainder.org/research/brain-for-blender/`), please comply with their **CC BY-SA 3.0** attribution and ShareAlike requirements separately and do not re-license those meshes as MIT.
