# Bistro for Graffitty

## Install

Needs Graffitty 0.0.16 or later. Choose **Bistro → Install** in Graffitty to download the world.

On desktop, you can also run `gft world install bistro`. It reads the same
[world.json](https://cdn.graffitty.com/worlds/bistro/world.json) as the app, checks the
download's size and SHA-256 against it, then replaces the `bistro` world folder.
Restart Graffitty and choose **View → World → Bistro**.

## Build the Lua world

Use Python 3.11+, Blender 5.2, uv and a current Graffitty checkout.
The build uses the shared Graffitty exporter and packer. No Godot runtime is required.

1. Put the [NVIDIA ORCA archive](https://developer.nvidia.com/orca/amazon-lumberyard-bistro) at `original/Bistro_v5_2.zip`.
2. Set `GRAFFITTY_SOURCE` to the Graffitty checkout.
3. Run `python3 pipeline.py prepare` to extract the source, bake lightmaps, denoise and export the Blender preview.
4. Run `python3 pipeline.py build` to convert the preview and authored views in `world.tscn` into GFT1 and camera data under `.build/lua/bistro`.
5. Run `python3 pipeline.py pack` to write the tar.zst, thumbnail and distribution manifest under `release/v0.0.3/zstd`.
   Graffitty installs these files from the CDN. The command also writes a ZIP and
   `SHA256SUMS` for manual downloads under `release/v0.0.3/github`.

`python3 pipeline.py all` runs all three stages. Use `--preset production` consistently
for a production bake. Use `--out` and `--release-out` for a separate package check.
Packaging replaces the local version in place. It never uploads files.

## Edit the world

Change `lua/init.lua`, `lua/world.json` or `lua/thumbnail.jpg` and rerun just `pack`.
Lua chooses 2D terminals on mobile and 3D elsewhere. It caps mobile textures
at 512 pixels. Keep large source and generated files outside Git.

[Godot regression workflow](GODOT.md) uses `godot_pipeline.py`.

## Credits

Amazon Lumberyard Bistro, Open Research Content Archive (ORCA), Amazon Lumberyard,
2017. Exterior environment map from HDRI Haven. See [scenery attribution](LICENSE.txt)
(CC BY 4.0) and [code license](LICENSE) (Apache 2.0).
