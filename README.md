# PES 17 → PES 21 Face Converter (Browser Edition)

A static website wrapper around the original conversion engine. The Python conversion code runs inside the browser using Pyodide/WebAssembly; the user does **not** install Python, packages, or a desktop application. Selected game files are processed locally in the browser and are not uploaded to a server.

## Run locally

Because the browser must fetch project assets, serve this folder over HTTP (do not open `index.html` directly):

```bash
python -m http.server 8000
```

Then open `http://localhost:8000`.

## Publish with GitHub Pages

1. Create a new public GitHub repository, for example `PES17to21-WebConverter`.
2. Upload **the contents of this folder** (not the enclosing folder) to the repository root. `index.html` must be at the root.
3. In the repository, open **Settings → Pages**.
4. Under **Build and deployment**, choose **Deploy from a branch**.
5. Choose branch **main** and folder **/(root)**, then click **Save**.
6. Wait for the Pages deployment to finish. The website URL will be `https://YOUR-USERNAME.github.io/PES17to21-WebConverter/`.

## Browser requirements

- A modern desktop browser (Chrome, Edge, or Firefox recommended).
- Internet access on first load to download Pyodide from jsDelivr. The conversion itself runs locally after the runtime and app assets load.
- Large CPKs and model folders need sufficient browser memory. Keep the tab open until the ZIP download begins.

## Important scope notes

- The converter's core parsing and conversion modules use Python's standard library; Tkinter, Pillow, NumPy, and the desktop-only preview are not required for the conversion path.
- This first browser edition preserves conversion/export, input folder/CPK selection, optional ID override, multiple-face handling, and conversion logs.
- The original desktop 3D preview (texture/solid/wireframe, rotate/zoom) is not included in this first edition. Eyes and mouth remain unconverted, and the template-based texture behavior remains as documented by the original project.
- Test with a copy of your files first. The source archive did not include a representative input face/CPK, so end-to-end compatibility with your specific game files has not yet been verified.

## Original project files

The `python/` directory contains the original converter and required modules/templates from the supplied project. The Tkinter desktop GUI and desktop-only Viewer module are intentionally omitted.
