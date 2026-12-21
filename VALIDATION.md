# Validation record

## Automated testing on Windows

Tests used real assets from the installed PES 2021 game and the user's existing LiveCPK facepack. They wrote installations to disposable Sider directories. The installed game archives and active Sider configurations were used as read-only sources.

| Check | Observed outcome |
| --- | --- |
| Native import and round trip | Parsed real FMDL geometry, materials, UVs, weights and LODs. The identity edit of the source head was byte-identical. |
| Clean Windows setup | Launched the packaged worker with an empty cache, downloaded and verified all 13 pinned components, extracted Blender 4.5.3, opened the local models, read the installed game's shared assets and imported a real head with a GPU-rendered thumbnail. |
| Native geometry change | Applied a measured displacement, repacked, reopened, compared positions with expected values and verified the original triangle index arrays. |
| Hair replacement | Copied hair from a second native player package, resolved its FTEX dependencies, and verified its mesh vertex counts on re-import. |
| Player relink and package | Rewrote indexed player references to a different-length ID. Reopened the FPK and companion FPKD, checked material paths and synchronized existing loose mirrors. |
| Texture conversion | Replaced a real native texture, encoded its DDS and FTEX, and read it back. An independent regression test preserved RGB colour under zero material alpha. |
| Sider operations | Installed twice, checked override priority and deduplication, restored both versions and rejected a deliberately truncated FTEX before installation. A journal-recovery test restored an interrupted installation. |
| CPK and library | Imported complete faces directly from the installed base-game CPK and existing LiveCPK directories. The development catalog reached nine local templates, including a bald candidate. Blender reported GPU rendering on the RTX 4060 Ti. |
| Desktop workflow | A Qt integration test added a photo through the photo-input signal, entered the ID in the main window, clicked Generate & Install Face, displayed the native orbit view, switched to the source photograph and restored the test player. The rendered window was visually inspected. |
| Multi-photo packaged executable | The frozen application accepted two different NASA portraits of the same subject, one JPEG and one WebP. At 2048 it projected 1,345,087 UV texels. It reopened two native models, resolved nine local and nine shared texture references, and installed the player folder into an isolated Sider root. The measured neck shift was 0.000 mm and the 98th percentile change in hair-root distance was 0.301 mm for this fixture. |
| Texture resolutions | Generation runs exercised 1024, 2048, and 4096. The 4096 run used strip-based baking and completed a validation/install cycle. |
| Automated suite | Nine tests passed with the real asset and desktop integrations enabled. Input path handling, FPK size and type checks, INI encoding, wrong textures, Sider recovery and the UI workflow have explicit coverage. |

The preview and shader pipeline use the donor material channels plus newly baked base colour. The shape estimates and texture projections depend on photo quality. The geometric checks measure displacement and triangle orientation relative to the source package. They cannot certify every animated pose, hair intersection or camera distance.

## In-game status

**No actual PES 2021 gameplay or Edit Mode session was verified.** The test player IDs belonged to isolated test directories. File validation and an operational installer establish different facts from an observed game session. No likeness score, facial animation benchmark, or confirmed in-game compatibility result is available.

## In-game acceptance checklist

Use a real player ID supplied through the application UI. Record the game data pack, active Sider version, player ID and exported validation report with any result.

- [ ] Open the player in Edit Mode and confirm Sider selects the generated face.
- [ ] Rotate the player under the edit camera and check identity, eye position and scalp coverage.
- [ ] Inspect a close-up during the pre-match sequence or a cutscene.
- [ ] Play a match and examine the face at normal gameplay distance and through LOD changes.
- [ ] Check wide and close replay cameras.
- [ ] Watch blinks, expressions, jaw motion, mouth opening and teeth.
- [ ] Inspect hair transparency, hairline, ear clipping and profile views.
- [ ] Examine the neck seam with head turns and different kits.
- [ ] Compare daylight, stadium floodlights and shadow transitions.
- [ ] Restore the previous face, restart Sider and confirm that the original appearance returns.

## Reproduction

Run the commands in the README after setup. Use `PES_TEST_PHOTO` to enable the real desktop integration test and `PES_FACE_FIXTURES` if automatic fixture discovery does not match your installation. The model/download checksums live in `components.json`. Each export includes its own `validation.json`; detailed job events live under `.local/runs`.

