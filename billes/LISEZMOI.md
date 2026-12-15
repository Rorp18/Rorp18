# billes.py : billes sur une pièce de révolution → points Creo (.pts)

Seul Python 3.5 ou plus récent est nécessaire (aucune installation).

- **billes_copier_coller.py**: the file to send by Outlook. It contains
  the whole program, compressed, with no indentation: copy ALL of the text into
  a `script.py` file and run it (double-click or `python script.py`). The page
  opens in the browser by itself. Do **not** run it through an AI.
  If the copy is damaged, a message says so when it starts.
  `python script.py --source` rewrites the readable code (`billes_lisible.py`).
- **billes.py**: the same program in readable form (web page and AI
  mini manual included at the end of the file, section 5).
- **decoder.py** : pour LIRE le code avant de lancer quoi que ce soit.
  `python decoder.py script.py` écrit, sans rien lancer : `script_lisible.py`
  (programme complet), `script_page.html` (la page seule) et
  `script_manuel.md` (le mini manuel de l'IA), `script_page3d.html` (page Bêta 3D).
  Lui aussi sans indentation (copier-coller possible).
- **fabriquer_copier_coller.py**: regenerates `billes_copier_coller.py` after
  a change to `billes.py`.

**Bêta 3D** (lien en haut de la page, ou adresse `/3d`) : remplit de billes,
en plusieurs couches, le volume entre deux parois coaxiales (cylindres ou
cônes : Ø en bas et Ø en haut), et exporte le .pts. Plusieurs rangements sont
essayés, le meilleur est gardé. Mode « Profils libres » : chaque paroi
est décrite par des formes (cylindre, cône, zone plate, arc), comme sur la
page principale, ou reprise de la page principale ; on choisit par où
arrivent les billes, et une poche derrière un passage plus étroit qu'une
bille reste vide. Retraits : secteur, nervures, clic sur une
bille dans la vue 3D. Le placement est gardé en mémoire : un retrait est
instantané.

Exported files go into the `export_billes` folder, next to the script.
