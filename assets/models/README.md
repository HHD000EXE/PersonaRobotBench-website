# Task 1 shared desk

`shared-desk.glb` shows the v2 rendering of the Task 1 initial scene. Its source entry layer is `tasks/shared_desk/scenes/shared_desk_g1.usda`. The export includes the release room, furniture, robot, and task objects at their authored poses. The browser displays the scene using the bundled HDR environment. The [model record](shared-desk.provenance.json) lists the exact source-layer hashes, texture hashes, model credits and conversions.

The G1 body's metallic reflectance, diffuse color and roughness come from Unitree's authored material. The static model maps these values into glTF PBR for browser rendering. It simplifies the largest untextured robot parts and resizes textures for delivery.

The Unitree G1 is distributed with the [vendor license](../vendor/LICENSE.unitree). The mouse is *Computer mouse.* by kubassa, and the mug is *Classic Red Coffee Mug* by hungry_beagle. Both are adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [model record](shared-desk.provenance.json) links to the original assets and the Poly Haven CC0 room models. The viewer uses [model-viewer](../vendor/LICENSE.model-viewer).

To regenerate the model, install usd-core, NumPy, trimesh, Pillow, fast-simplification and FFmpeg. Then run the following from the website source tree, using a source checkout containing the complete release room textures.

```sh
python tools/export_scene.py SOURCE_ROOT assets/models/shared-desk.glb \
  --source-repository MatrAIx-ai/PersonaRobotBench-release \
  --source-revision bcdd273156f19592138563d3dae6949a805b9037
```

Use a checkout of the public v2 commit above. It contains the source textures referenced by the scene. The model record retains the original capture revisions.
