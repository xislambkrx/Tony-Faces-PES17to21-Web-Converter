import fnmatch
import os
import re
import zlib

#
# Support code for PES 17 face / hair folders. This module is deliberately free of any
# blender (bpy) dependency, so that it can be tested outside of blender.
#
# A PES 17 face folder looks like this:
#
#   7511/
#     face.xml                  <- lists the .model files of the face, and a .mtl for each of them
#     face_high_win32.model
#     face.mtl                  <- material definitions: which textures a material uses
#     face.dds, face_normal.dds, face_specular_roughness.dds, eye_*.dds, ...
#     hair/
#       hair_high_win32.model, hairHi.mtl, hair_col.dds, hair_spe.dds, ...
#
# This module:
# - parses face.xml, and resolves the wildcard (*) model paths, case-insensitively;
# - finds the .mtl files that belong to each .model;
# - extracts the textures each material uses from the .mtl, in a deliberately lenient way
#   (the .mtl format is not documented, so it is scanned for texture file names rather than
#   parsed field by field);
# - if the .mtl does not tell, falls back on the PES file naming convention
#   (<material>.dds, <material>_normal.dds, <material>_specular_roughness.dds, <material>_col.dds, ...).
#

TEXTURE_EXTENSIONS = ('.dds', '.png', '.tga', '.jpg', '.jpeg', '.bmp')

ALPHA_PATTERN = re.compile(r'hair|lash|brow|beard|mustache|alpha|opacity')

MAIN_KINDS = ('color', 'normal', 'specular')



#
# Case-insensitive file lookup. PES folders come from Windows, and may be used on case-sensitive systems.
#

def _hasWildcard(text):
	return '*' in text or '?' in text or '[' in text

def globCI(baseDir, relativePath):
	relativePath = relativePath.replace('\\', '/')
	parts = [part for part in relativePath.split('/') if part not in ('', '.')]
	results = [baseDir]
	for part in parts:
		nextResults = []
		lowerPart = part.lower()
		for current in results:
			if part == '..':
				nextResults.append(os.path.dirname(current))
				continue
			try:
				names = sorted(os.listdir(current))
			except OSError:
				continue
			for name in names:
				lowerName = name.lower()
				if _hasWildcard(part):
					if fnmatch.fnmatchcase(lowerName, lowerPart):
						nextResults.append(os.path.join(current, name))
				elif lowerName == lowerPart:
					nextResults.append(os.path.join(current, name))
		results = nextResults
		if len(results) == 0:
			break
	return results

def _findFileCI(directory, name):
	for path in globCI(directory, name):
		if os.path.isfile(path):
			return path
	return None



#
# face.xml
#

class FaceModelEntry:
	def __init__(self, modelPath, entryType, level, baseDir, mtlPaths, listed):
		self.modelPath = modelPath
		self.entryType = entryType
		self.level = level
		self.baseDir = baseDir
		self.mtlPaths = mtlPaths
		self.listed = listed

class FaceEntries:
	def __init__(self, directory):
		self.directory = directory
		self.xmlPath = None
		self.entries = []
		self.messages = []

def parseModelElements(text):
	text = re.sub(r'<!--.*?-->', '', text, flags = re.DOTALL)
	# The <dif> element contains a big base64 blob that is irrelevant here.
	text = re.sub(r'<dif\b.*?</dif\s*>', '', text, flags = re.DOTALL | re.IGNORECASE)
	elements = []
	for match in re.finditer(r'<model\b([^>]*?)/?>', text, flags = re.DOTALL | re.IGNORECASE):
		attributes = {}
		for attribute in re.finditer(r'([A-Za-z_][\w\-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', match.group(1)):
			value = attribute.group(2) if attribute.group(2) is not None else attribute.group(3)
			attributes[attribute.group(1).lower()] = value
		elements.append(attributes)
	return elements

def _modelNameTokens(path):
	stem = os.path.splitext(os.path.basename(path))[0].lower()
	return [token for token in re.split(r'[^a-z0-9]+', stem) if token]

def candidateMtlPaths(baseDir, declaredPath, modelPath):
	#
	# The .mtl declared in face.xml comes first. Other .mtl files in the same directory as the
	# .model follow as fallbacks, in case the declared one does not exist (the declared name and
	# the real name do not always agree in community-made faces), or does not define everything.
	#
	result = []
	if declaredPath:
		for path in globCI(baseDir, declaredPath):
			if os.path.isfile(path) and path not in result:
				result.append(path)

	modelDir = os.path.dirname(modelPath)
	modelTokens = _modelNameTokens(modelPath)
	others = []
	try:
		names = sorted(os.listdir(modelDir))
	except OSError:
		names = []
	for name in names:
		path = os.path.join(modelDir, name)
		if name.lower().endswith('.mtl') and os.path.isfile(path) and path not in result:
			mtlStem = os.path.splitext(name)[0].lower()
			score = 0
			if len(modelTokens) > 0 and mtlStem.startswith(modelTokens[0]):
				score = 1
			others.append((-score, name.lower(), path))
	others.sort()
	result += [path for (score, lowerName, path) in others]
	return result

def loadEntries(path, includeUnlisted = False):
	path = os.path.abspath(path)
	if os.path.isdir(path):
		directory = path
		xmlPath = _findFileCI(directory, 'face.xml')
		singleModel = None
	elif path.lower().endswith('.xml'):
		directory = os.path.dirname(path)
		xmlPath = path
		singleModel = None
	else:
		directory = os.path.dirname(path)
		xmlPath = _findFileCI(directory, 'face.xml')
		singleModel = path

	result = FaceEntries(directory)
	result.xmlPath = xmlPath
	listed = set()

	if xmlPath is not None:
		with open(xmlPath, 'rb') as stream:
			text = stream.read().decode('utf-8-sig', 'replace')
		baseDir = os.path.dirname(xmlPath)
		for attributes in parseModelElements(text):
			modelPattern = attributes.get('path')
			if not modelPattern:
				continue
			matches = [p for p in globCI(baseDir, modelPattern) if os.path.isfile(p)]
			if len(matches) > 1:
				win32 = [p for p in matches if 'win32' in os.path.basename(p).lower()]
				if len(win32) > 0:
					matches = win32
			if len(matches) == 0:
				result.messages.append("face.xml refers to '%s', which does not exist" % modelPattern)
				continue
			for modelPath in matches:
				key = os.path.normcase(modelPath)
				if key in listed:
					continue
				listed.add(key)
				result.entries.append(FaceModelEntry(
					modelPath,
					attributes.get('type', ''),
					attributes.get('level', ''),
					baseDir,
					candidateMtlPaths(baseDir, attributes.get('material'), modelPath),
					True,
				))
	elif singleModel is None:
		result.messages.append("No face.xml found in '%s'" % directory)

	if singleModel is not None and os.path.normcase(singleModel) not in listed:
		if xmlPath is not None:
			result.messages.append("'%s' is not listed in face.xml; importing it anyway" % os.path.basename(singleModel))
		listed.add(os.path.normcase(singleModel))
		result.entries.append(FaceModelEntry(
			singleModel, '', '', directory, candidateMtlPaths(directory, None, singleModel), False,
		))

	if includeUnlisted or xmlPath is None and singleModel is None:
		for (dirpath, dirnames, filenames) in os.walk(directory):
			dirnames.sort()
			for filename in sorted(filenames):
				if not filename.lower().endswith('.model'):
					continue
				modelPath = os.path.join(dirpath, filename)
				if os.path.normcase(modelPath) in listed:
					continue
				listed.add(os.path.normcase(modelPath))
				result.entries.append(FaceModelEntry(
					modelPath, '', '', directory, candidateMtlPaths(directory, None, modelPath), False,
				))

	return result



#
# Textures
#

class TextureSet:
	def __init__(self):
		self.color = None
		self.normal = None
		self.specular = None
		# list of (kind, path) for textures that are neither of the above (occlusion, reflection, ...)
		self.extras = []
		self.alpha = False
		self.source = ''

	def isEmpty(self):
		return self.color is None and self.normal is None and self.specular is None and len(self.extras) == 0

	def describe(self):
		def name(path):
			return None if path is None else os.path.basename(path)
		return "color=%s normal=%s specular=%s extras=%s" % (
			name(self.color), name(self.normal), name(self.specular), [os.path.basename(p) for (k, p) in self.extras],
		)

def _classifyText(text):
	lower = text.lower()
	words = [word for word in re.split(r'[^a-z0-9]+', lower) if word]
	if 'normal' in lower or 'nrm' in words or 'nor' in words or 'nm' in words:
		return 'normal'
	if 'spec' in lower or 'spe' in words or 'rough' in lower or 'gloss' in lower:
		return 'specular'
	if 'occlusion' in lower or 'ao' in words:
		return 'occlusion'
	if 'translucent' in lower or 'height' in lower:
		return 'translucent'
	if 'reflection' in lower:
		return 'reflection'
	if 'sub' in words and ('color' in words or 'col' in words):
		return 'color_sub'
	if 'color' in words or 'col' in words or 'diffuse' in lower or 'albedo' in lower or 'base' in words:
		return 'color'
	return None

def classifyTexture(parameterName, path):
	stem = os.path.splitext(os.path.basename(path))[0]
	for text in (stem, parameterName):
		kind = _classifyText(text)
		if kind is not None:
			return kind
	return 'color'

def buildTextureSet(references, materialName):
	textureSet = TextureSet()
	for (parameterName, path) in references:
		kind = classifyTexture(parameterName, path)
		if kind in MAIN_KINDS and getattr(textureSet, kind) is None:
			setattr(textureSet, kind, path)
		elif path not in (textureSet.color, textureSet.normal, textureSet.specular) and path not in [p for (k, p) in textureSet.extras]:
			textureSet.extras.append((kind, path))
	updateAlphaFlag(textureSet, materialName)
	return textureSet

def updateAlphaFlag(textureSet, materialName):
	texts = [materialName.lower()]
	if textureSet.color is not None:
		texts.append(os.path.basename(textureSet.color).lower())
	textureSet.alpha = any(ALPHA_PATTERN.search(text) is not None for text in texts)



#
# .mtl scanning
#

_TOKEN_BYTES = re.compile(rb'[A-Za-z0-9_\-\.\\/:]{2,}')
_TOKEN_TEXT = re.compile(r'[A-Za-z0-9_\-\.\\/:]{2,}')

def _isTextureToken(token):
	return token.lower().endswith(TEXTURE_EXTENSIONS)

def tokenizeMtl(path):
	with open(path, 'rb') as stream:
		data = stream.read()

	# Some PES files are stored zlib-compressed, with a 16 byte header.
	if len(data) >= 16 and data[4:8] == b'ESYS':
		try:
			data = zlib.decompress(data[16:])
		except zlib.error:
			pass

	tokens = [token.decode('ascii') for token in _TOKEN_BYTES.findall(data)]
	if not any(_isTextureToken(token) for token in tokens):
		# Maybe a UTF-16 file.
		for offset in (0, 1):
			chunk = data[offset:]
			chunk = chunk[:len(chunk) - (len(chunk) % 2)]
			wide = _TOKEN_TEXT.findall(chunk.decode('utf-16-le', 'ignore'))
			if any(_isTextureToken(token) for token in wide):
				tokens = wide
				break
	return tokens

def findTexture(token, searchDirs):
	cleaned = token.replace('\\', '/')
	attempts = [cleaned]
	if len(cleaned) > 4:
		# Binary formats can have a stray length byte glued on to the start of a string.
		attempts += [cleaned[1:], cleaned[2:]]
	for attempt in attempts:
		if not _isTextureToken(attempt):
			continue
		base = attempt.split('/')[-1]
		for directory in searchDirs:
			for relative in (attempt.lstrip('/'), base):
				for path in globCI(directory, relative):
					if os.path.isfile(path):
						return path
	return None

def parseMtl(path, materialNames, searchDirs):
	#
	# Walks over all words in the file, in order. A word that is a known material name starts a new
	# material section; each texture file name that follows belongs to the current material.
	# The word before a texture file name is remembered as the name of the shader parameter it feeds,
	# which helps to tell color / normal / specular textures apart.
	#
	# Returns a list of (materialName, [(parameterName, texturePath), ...]); materialName is None for textures that
	# precede any material name.
	#
	lowerNames = {}
	for name in materialNames:
		lowerNames[name.lower()] = name

	sections = []
	current = None
	previous = ''
	for token in tokenizeMtl(path):
		lower = token.lower()
		if not _isTextureToken(token) and lower in lowerNames:
			current = [lowerNames[lower], []]
			sections.append(current)
			previous = token
			continue

		texturePath = findTexture(token, searchDirs) if _isTextureToken(token) else None
		if texturePath is not None:
			if current is None:
				current = [None, []]
				sections.append(current)
			current[1].append((previous, texturePath))
		else:
			previous = token
	return [(name, references) for (name, references) in sections]



#
# Per-material texture lookup
#

class MaterialResolver:
	def __init__(self, entry, materialNames, useMtl = True, log = None):
		self.entry = entry
		self.materialNames = sorted(set(materialNames))
		self.log = log if log is not None else (lambda message: None)

		modelDir = os.path.dirname(entry.modelPath)
		self.modelDir = modelDir
		self.mtlReferences = {}
		self.searchDirs = []
		for directory in [os.path.dirname(path) for path in entry.mtlPaths] + [modelDir, entry.baseDir]:
			if directory not in self.searchDirs:
				self.searchDirs.append(directory)

		if useMtl:
			for mtlPath in entry.mtlPaths:
				dirs = [os.path.dirname(mtlPath)] + [d for d in self.searchDirs if d != os.path.dirname(mtlPath)]
				try:
					sections = parseMtl(mtlPath, self.materialNames, dirs)
				except (OSError, ValueError) as error:
					self.log("[PES17] could not read %s: %s" % (mtlPath, error))
					continue
				found = 0
				for (name, references) in sections:
					if name is None:
						continue
					if name not in self.mtlReferences and len(references) > 0:
						self.mtlReferences[name] = references
						found += 1
				self.log("[PES17] %s: %d known materials with textures found in %s" % (
					os.path.basename(entry.modelPath), found, os.path.basename(mtlPath),
				))

	def _textureSetFromNames(self, materialName):
		#
		# Assign every texture file in a directory to the longest material name that is a prefix of it,
		# so that 'hair_parts_col.dds' goes to 'hair_parts' rather than to 'hair'.
		#
		names = sorted(set(self.materialNames + [materialName]), key = len, reverse = True)
		for directory in self.searchDirs:
			try:
				filenames = sorted(os.listdir(directory))
			except OSError:
				continue
			references = []
			for filename in filenames:
				if not filename.lower().endswith(TEXTURE_EXTENSIONS):
					continue
				stem = os.path.splitext(filename)[0].lower()
				owner = None
				for name in names:
					lowerName = name.lower()
					if stem == lowerName or stem.startswith(lowerName + '_'):
						owner = name
						break
				if owner == materialName:
					references.append(('', os.path.join(directory, filename)))
			if len(references) > 0:
				return buildTextureSet(references, materialName)
		return None

	def _textureSetFromModelName(self, materialName):
		#
		# Last resort: use the first word of the model file name (face_high_win32.model -> face)
		# as a stand-in for the material name.
		#
		tokens = _modelNameTokens(self.entry.modelPath)
		if len(tokens) == 0:
			return None
		prefix = tokens[0]
		references = []
		for filename in sorted(os.listdir(self.modelDir)) if os.path.isdir(self.modelDir) else []:
			stem = os.path.splitext(filename)[0].lower()
			if filename.lower().endswith(TEXTURE_EXTENSIONS) and (stem == prefix or stem.startswith(prefix + '_')):
				references.append(('', os.path.join(self.modelDir, filename)))
		if len(references) == 0:
			return None
		return buildTextureSet(references, materialName)

	def textureSetFor(self, materialName):
		textureSet = None
		if materialName in self.mtlReferences:
			textureSet = buildTextureSet(self.mtlReferences[materialName], materialName)
			textureSet.source = 'mtl'

		if textureSet is None or textureSet.color is None or textureSet.normal is None or textureSet.specular is None:
			fallback = self._textureSetFromNames(materialName)
			if fallback is not None:
				fallback.source = 'filenames'
				if textureSet is None:
					textureSet = fallback
				else:
					# Fill in whatever the .mtl did not provide.
					for kind in MAIN_KINDS:
						if getattr(textureSet, kind) is None and getattr(fallback, kind) is not None:
							setattr(textureSet, kind, getattr(fallback, kind))
					known = [p for (k, p) in textureSet.extras]
					textureSet.extras += [(k, p) for (k, p) in fallback.extras if p not in known]
					textureSet.source = 'mtl+filenames'
					updateAlphaFlag(textureSet, materialName)

		if textureSet is None:
			textureSet = self._textureSetFromModelName(materialName)
			if textureSet is not None:
				textureSet.source = 'model file name'

		if textureSet is None:
			textureSet = TextureSet()
			textureSet.source = 'none found'
			updateAlphaFlag(textureSet, materialName)

		self.log("[PES17] %s / material '%s' (from %s): %s" % (
			os.path.basename(self.entry.modelPath), materialName, textureSet.source, textureSet.describe(),
		))
		return textureSet
