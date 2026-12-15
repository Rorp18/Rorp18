# =====================================================================
# DECODEUR : remet en clair le programme contenu dans une version
# "copier-coller" (script.py), SANS LE LANCER. Ce fichier ne fait que
# lire le fichier encode et ecrire le code en clair a cote : on peut le
# lire en entier avant de s'en servir. Aucune indentation : il supporte
# lui aussi le copier-coller.
# Usage : python decoder.py script.py
#         (ou double-clic : il prend script.py ou billes_copier_coller.py
#         s'il est dans le meme dossier)
# Resultat : script_lisible.py, a ouvrir avec le Bloc-notes pour le lire.
# =====================================================================
import base64, hashlib, os, re, sys, zlib
ICI = os.path.dirname(os.path.abspath(__file__))
NOMS = sys.argv[1:] or [os.path.join(ICI, n) for n in ('script.py', 'billes_copier_coller.py') if os.path.isfile(os.path.join(ICI, n))]
if not NOMS: print('Indiquer le fichier a decoder : python decoder.py script.py'); NOMS = [input('Fichier a decoder : ').strip().strip('"')]
SRC = NOMS[0]
T = open(SRC, encoding='utf-8-sig', errors='replace').read()
M = re.search(r'EMPREINTE\s*=\s*.([0-9a-f]{16}).*?D\s*=\s*"""(.*?)"""', T, re.S)
try: C = zlib.decompress(base64.b64decode(re.sub('[^A-Za-z0-9+/=]', '', M.group(2))))
except Exception: C = b''
OK = bool(M) and hashlib.sha256(C).hexdigest()[:16] == M.group(1)
SORTIE = os.path.splitext(SRC)[0] + '_lisible.py'
if OK: open(SORTIE, 'wb').write(C)
print(('Code en clair ecrit dans : ' + SORTIE + ' (%d lignes). Rien n\'a ete lance.' % C.count(b'\n')) if OK else 'COPIE ABIMEE ou fichier non encode : rien n\'a ete ecrit.')
try: input('Entree pour fermer...')
except Exception: pass
