# =====================================================================
# DECODEUR : remet en clair le programme contenu dans une version
# "copier-coller" (script.py), SANS LE LANCER. Ce fichier ne fait que
# lire le fichier encode et ecrire 3 fichiers en clair a cote : on peut le
# lire en entier avant de s'en servir. Aucune indentation : il supporte
# lui aussi le copier-coller.
# Usage : python decoder.py script.py
#         (ou double-clic : il prend script.py ou billes_copier_coller.py
#         s'il est dans le meme dossier)
# Resultat, a ouvrir avec le Bloc-notes pour les lire :
#   script_lisible.py  le programme complet (calcul + page + manuel)
#   script_page.html   la page web seule (sections HTML, style, JavaScript)
#   script_page3d.html la page Beta 3D seule (billes entre deux cylindres)
#   script_manuel.md   le mini manuel envoye a l'assistant IA
# La page seule s'ouvre aussi dans le navigateur pour la regarder, mais
# elle ne calcule rien sans le programme Python (bandeau rouge normal).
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
BASE = os.path.splitext(SRC)[0]
if not OK: print('COPIE ABIMEE ou fichier non encode : rien n\'a ete ecrit.')
if OK: open(BASE + '_lisible.py', 'wb').write(C); print('Programme complet : ' + BASE + '_lisible.py (%d lignes)' % C.count(b'\n'))
TXT = C.decode('utf-8', 'replace')
P = re.search(r"\nPAGE = r'''\n?(.*?)\n'''", TXT, re.S)
if OK and P: open(BASE + '_page.html', 'w', encoding='utf-8', newline='\n').write(P.group(1) + '\n'); print('Page web seule     : ' + BASE + '_page.html')
P3 = re.search(r"\nPAGE3D = r'''\n?(.*?)\n'''", TXT, re.S)
if OK and P3: open(BASE + '_page3d.html', 'w', encoding='utf-8', newline='\n').write(P3.group(1) + '\n'); print('Page Beta 3D seule : ' + BASE + '_page3d.html')
G = re.search(r"\nMANUEL = r'''\n?(.*?)\n'''", TXT, re.S)
if OK and G: open(BASE + '_manuel.md', 'w', encoding='utf-8', newline='\n').write(G.group(1) + '\n'); print('Mini manuel IA     : ' + BASE + '_manuel.md')
if OK: print('Rien n\'a ete lance.')
try: input('Entree pour fermer...')
except Exception: pass
