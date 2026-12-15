#!/usr/bin/env python3
# Fabrique billes_copier_coller.py a partir de billes.py : le programme
# entier est compresse en un bloc de lettres (base64), entoure de quelques
# lignes SANS AUCUNE INDENTATION. Ce fichier supporte donc un passage par
# copier-coller (Outlook, Teams...) qui supprime les indentations, ajoute
# des espaces ou coupe les lignes.
# Usage : python fabriquer_copier_coller.py
import base64, hashlib, os, zlib

ICI = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(ICI, 'billes.py'), 'rb').read()
b64 = base64.b64encode(zlib.compress(src, 9)).decode('ascii')
bloc = '\n'.join(b64[i:i + 76] for i in range(0, len(b64), 76))
empreinte = hashlib.sha256(src).hexdigest()[:16]

TETE = '''# =====================================================================
# billes.py - VERSION COPIER-COLLER (un seul fichier, Python 3.5+)
# Le programme complet est range, compresse, dans le bloc de lettres
# ci-dessous. Ce fichier n'a AUCUNE indentation : on peut le transmettre
# par copier-coller (Outlook...), les espaces et retours a la ligne en
# trop ou en moins ne genent pas. NE PAS le faire repasser par une IA.
# Il suffit de copier TOUT le texte, du premier au dernier caractere,
# dans un fichier .py (Bloc-notes : enregistrer sous "script.py", type
# "Tous les fichiers"), puis de le lancer (double-clic ou python script.py).
# Si la copie est abimee, un message le dit clairement au lancement.
# Pour LIRE le code AVANT de lancer quoi que ce soit : decoder.py
# (python decoder.py script.py -> script_lisible.py, rien n'est lance).
# =====================================================================
import base64, hashlib, os, re, sys, zlib
EMPREINTE = '%s'
D = """
%s
"""
try: C = zlib.decompress(base64.b64decode(re.sub('[^A-Za-z0-9+/=]', '', D)))
except Exception: C = b''
OK = hashlib.sha256(C).hexdigest()[:16] == EMPREINTE
if not OK: print('COPIE ABIMEE : le bloc de lettres est incomplet ou modifie.'); print('Recopier TOUT le texte du fichier, sans le faire passer par une IA.'); input('Entree pour fermer...'); sys.exit(1)
if '--source' in sys.argv: F = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'billes_lisible.py'); open(F, 'wb').write(C); print('Code lisible ecrit dans', F); sys.exit(0)
exec(compile(C.decode('utf-8'), 'billes.py', 'exec'), {'__name__': '__main__', '__file__': os.path.abspath(__file__), '__builtins__': __builtins__})
'''

with open(os.path.join(ICI, 'billes_copier_coller.py'), 'w', newline='\n') as f:
    f.write(TETE % (empreinte, bloc))
print('billes_copier_coller.py ecrit : %d lignes, empreinte %s'
      % (TETE.count('\n') + bloc.count('\n') + 1, empreinte))
