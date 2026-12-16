const $ = (id) => document.getElementById(id);
let selectedFiles = [];
let pyodide = null;
let busy = false;

function log(message) {
  const box = $('log');
  box.textContent += `${String(message)}\n`;
  box.scrollTop = box.scrollHeight;
}
function setRuntime(state, message) {
  $('runtimeDot').className = `dot ${state}`;
  $('runtimeText').textContent = message;
}
function refreshSelection(files) {
  selectedFiles = Array.from(files || []);
  const valid = selectedFiles.length > 0;
  $('convertBtn').disabled = !valid || busy || !pyodide;
  if (!valid) {
    $('fileSummary').innerHTML = '<span class="muted">No input selected</span>';
    return;
  }
  const total = selectedFiles.reduce((n, f) => n + f.size, 0);
  const size = total > 1024 * 1024 ? `${(total / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(total / 1024))} KB`;
  $('fileSummary').textContent = `${selectedFiles.length} file(s) selected · ${size} · ${selectedFiles[0].webkitRelativePath ? 'Folder input' : 'File input'}`;
  log(`Selected ${selectedFiles.length} file(s) (${size}).`);
}

$('chooseFolder').addEventListener('click', () => $('folderInput').click());
$('chooseCpk').addEventListener('click', () => $('cpkInput').click());
$('folderInput').addEventListener('change', e => refreshSelection(e.target.files));
$('cpkInput').addEventListener('change', e => refreshSelection(e.target.files));
$('dropzone').addEventListener('click', e => { if (!e.target.closest('button')) $('folderInput').click(); });
$('dropzone').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('folderInput').click(); } });
for (const name of ['dragenter', 'dragover']) $('dropzone').addEventListener(name, e => { e.preventDefault(); $('dropzone').classList.add('over'); });
for (const name of ['dragleave', 'drop']) $('dropzone').addEventListener(name, e => { e.preventDefault(); $('dropzone').classList.remove('over'); });
$('dropzone').addEventListener('drop', e => {
  const files = Array.from(e.dataTransfer.files || []);
  if (files.length) refreshSelection(files);
});
$('clearLog').addEventListener('click', () => $('log').textContent = 'Log cleared.\n');

async function boot() {
  try {
    log('Loading the in-browser Python runtime (first load may take a little while)…');
    pyodide = await loadPyodide({ indexURL: 'https://cdn.jsdelivr.net/pyodide/v0.29.3/full/' });
    pyodide.FS.mkdirTree('/app/python/lib');
    pyodide.FS.mkdirTree('/app/python/template');
    setRuntime('ready', 'Browser engine ready');
    $('convertBtn').disabled = !selectedFiles.length || busy;
    log('Browser engine ready. No Python installation is needed.');
  } catch (error) {
    setRuntime('error', 'Could not load browser engine');
    log(`Runtime error: ${error.message || error}`);
  }
}

async function writeStaticAssets() {
  const assets = [
    'python/converter.py',
    'python/lib/Cpk.py', 'python/lib/FmdlFile.py', 'python/lib/Ftex.py',
    'python/lib/ModelFile.py', 'python/lib/Pes17Face.py',
    'python/template/eye_occlusion_alp.ftex', 'python/template/face.fpkd',
    'python/template/face_high.fmdl', 'python/template/face_trm.ftex',
    'python/template/hair_high.fmdl'
  ];
  for (const path of assets) {
    const response = await fetch(path);
    if (!response.ok) throw new Error(`Could not load required project asset: ${path}`);
    const bytes = new Uint8Array(await response.arrayBuffer());
    const target = `/app/${path}`;
    const parent = target.slice(0, target.lastIndexOf('/'));
    pyodide.FS.mkdirTree(parent);
    pyodide.FS.writeFile(target, bytes);
  }
  pyodide.runPython("import sys; sys.path.insert(0, '/app/python')");
}

function safeRelativePath(file) {
  let path = file.webkitRelativePath || file.name;
  path = path.replace(/\\/g, '/').replace(/^\/+/, '');
  const parts = path.split('/').filter(p => p && p !== '.' && p !== '..');
  return parts.join('/');
}

async function convert() {
  if (busy || !selectedFiles.length) return;
  busy = true;
  $('convertBtn').disabled = true;
  $('progressWrap').hidden = false;
  $('progressBar').style.width = '8%';
  $('progressLabel').textContent = 'Preparing files…';
  log('----------------------------------------');
  log('Starting conversion…');
  try {
    if (!pyodide) throw new Error('The browser engine is not ready. Refresh the page and try again.');
    await writeStaticAssets();
    try { pyodide.FS.rm('/input', { recursive: true }); } catch (_) {}
    pyodide.FS.mkdirTree('/input');
    try { pyodide.FS.mkdirTree('/output'); } catch (_) {}
    try { pyodide.FS.rm('/output', { recursive: true }); } catch (_) {}
    pyodide.FS.mkdirTree('/output');
    const paths = [];
    for (let i = 0; i < selectedFiles.length; i++) {
      const file = selectedFiles[i];
      const relative = safeRelativePath(file);
      if (!relative) continue;
      const full = `/input/${relative}`;
      pyodide.FS.mkdirTree(full.slice(0, full.lastIndexOf('/')));
      pyodide.FS.writeFile(full, new Uint8Array(await file.arrayBuffer()));
      paths.push(relative);
      if (i % 10 === 0) {
        $('progressBar').style.width = `${Math.min(35, 10 + i / selectedFiles.length * 25)}%`;
        $('progressLabel').textContent = `Loading files ${i + 1}/${selectedFiles.length}…`;
        await new Promise(resolve => setTimeout(resolve, 0));
      }
    }
    if (!paths.length) throw new Error('No readable input files were selected.');
    const isFolder = selectedFiles.some(f => !!f.webkitRelativePath);
    let inputPath = '/input';
    if (!isFolder && paths.length === 1) inputPath = `/input/${paths[0]}`;
    else if (isFolder) {
      const first = paths[0].split('/')[0];
      const allSameRoot = paths.every(p => p.split('/')[0] === first);
      if (allSameRoot && paths.some(p => p.includes('/'))) inputPath = `/input/${first}`;
    }
    const overrideId = $('faceId').value.trim();
    if (overrideId && !/^\d{1,10}$/.test(overrideId)) throw new Error('Player ID must contain digits only (maximum 10 digits).');
    $('progressBar').style.width = '42%';
    $('progressLabel').textContent = 'Converting models and textures…';
    pyodide.globals.set('web_input_path', inputPath);
    pyodide.globals.set('web_override_id', overrideId);
    pyodide.globals.set('web_log', (message) => log(message));
    await pyodide.runPythonAsync(`
import os, zipfile
import converter
os.makedirs('/output', exist_ok=True)
converted = converter.convert_input(web_input_path, '/output', web_override_id, log=lambda m: web_log(str(m)))
with zipfile.ZipFile('/output.zip', 'w', compression=zipfile.ZIP_DEFLATED) as archive:
    for root, dirs, files in os.walk('/output'):
        for filename in files:
            full = os.path.join(root, filename)
            archive.write(full, os.path.relpath(full, '/output'))
web_result_count = len(converted)
`);
    $('progressBar').style.width = '90%';
    $('progressLabel').textContent = 'Preparing download…';
    const zipData = pyodide.FS.readFile('/output.zip');
    const blob = new Blob([zipData], { type: 'application/zip' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'PES17_to_PES21_converted.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    $('progressBar').style.width = '100%';
    $('progressLabel').textContent = 'Conversion complete';
    log('Conversion completed. Your ZIP download should start automatically.');
  } catch (error) {
    console.error(error);
    log(`ERROR: ${error.message || error}`);
    if (error.stack) log(error.stack.split('\n').slice(0, 5).join('\n'));
    $('progressLabel').textContent = 'Conversion failed';
    $('progressBar').style.width = '100%';
  } finally {
    busy = false;
    $('convertBtn').disabled = !selectedFiles.length || !pyodide;
  }
}
$('convertBtn').addEventListener('click', convert);
boot();
