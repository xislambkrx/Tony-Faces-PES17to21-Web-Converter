# Troubleshooting

| Symptom | What to check |
| --- | --- |
| The application opens setup again | A successful setup saves `.local/settings.json`. Keep the portable folder writable. A copied standalone distribution needs local setup on the destination machine. |
| The wrong Sider was detected | Choose the directory containing the active `sider.ini` under **Setup & library**. The game directory and the Sider directory are separate selections. |
| Setup cannot download a component | Open the job log under `.local/runs`. The exact source and SHA-256 are in `components.json`. Retry setup after connectivity returns. Completed downloads are reused. |
| No compatible templates appeared | Choose a complete numeric player folder containing `#Win/face.fpk` and its material-referenced FTEX textures, a parent facepack directory, or the game face CPK. Check the skipped-template messages. |
| A face or a texture fails validation | Inspect the path and material role in the log. An unsupported or incomplete source can rely on another player's textures. Supply a self-contained version. Installation requires successful validation. |
| The hair list is small | Import more installed facepacks or choose the game's face CPK and increase **Templates per source**. Each imported template consumes local disk space and thumbnail-rendering time. |
| Single face detection fails | Use a clear image with one face, sufficient pixel detail and a frontal or near-frontal view. Additional side views are accepted when the detector can localize the same face. |
| Likeness, hair or texture blends look wrong | Try neutral expression, consistent lighting, less occlusion and a sharper frontal photograph. Review alternatives in the hair browser. A small template library limits hairstyle coverage. |
| GPU is unavailable | CPU vision inference is the default on Windows. Blender selects CUDA when it finds a supported device. The processing log identifies the renderer used. |
| A job was cancelled or interrupted | Run the same request again. Cached photo analysis and completed geometry/texture checkpoints are reused. Export directories are published after validation. Sider operations recover a pending file transaction when the installer next obtains its lock. |
| The game still shows its old player | Verify the numeric ID, active Sider installation and the first active `cpk.root` in `[sider]`. Restart Sider and the game. Check the real `sider.log` and confirm the output contains `#Win/face.fpk` under the requested ID. |
| A generated face needs removal | Enter its ID, open **Advanced settings**, and choose **Uninstall face**. **Restore previous face** rolls back one version. Recovery copies are under the active Sider directory's `.ai-faces-history`. |
| A texture looks different in PES and the preview | The desktop view uses native geometry and base-colour textures. PES applies game-specific shaders, dynamic lighting, eye colour and animation. Compare in Edit Mode and under stadium lighting. |

A run contains `request.json`, structured events, worker output and diagnostics. Request logs contain local file paths. Treat these and the photo cache as private user data.

