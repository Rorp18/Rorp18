#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =====================================================================
#  billes.py v4.0 - Billes sur un profil de revolution compose :
#  cylindres, arcs (rayon de courbure), zones plates, cones enchaines.
#  Placement manuel ou optimise (maximum de billes), export .pts Creo.
#  100 % bibliotheque standard Python 3.6+ : aucune dependance.
#  UN SEUL FICHIER : la page web et le mini manuel de l'IA sont inclus
#  a la fin de ce fichier (section 5). Rien d'autre a installer.
#  Lancement : double-clic sur billes.py, ou  python billes.py
#              -> la page s'ouvre toute seule dans le navigateur.
#  Arret : bouton "Quitter" de la page (ou Ctrl+C dans la console)
#  Option : un fichier ASSISTANT_IA.md pose a cote remplace le mini
#  manuel integre.
# =====================================================================

# ==== SECTION 1/5 : PROFIL ET REGLES DE SUPPRESSION ==================
import ast, bisect, json, math, os, re, socket, sys, threading, time
import urllib.request, webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

ICI = os.path.dirname(os.path.abspath(__file__))
DOSSIER = os.path.join(ICI, 'export_billes')       # fichiers exportes
GUIDE = os.path.join(ICI, 'ASSISTANT_IA.md')       # manuel perso (option)
E = 1e-6                                 # tolerance numerique
VERSION = '4.2'                          # doit valoir celle de la page
MAXB = 150000                            # plafond de billes calculees
ETAT = {'n': 0, 'n3d': 0}                # numero du dernier calcul demande


class Abandon(Exception):
    """Un calcul plus recent a ete demande : on arrete celui-ci."""


class Trop(Exception):
    """Trop de billes : on refuse plutot que de bloquer le PC."""


def veille(P):
    """Leve Abandon si la page a demande un calcul plus recent."""
    if P.get('_n') is not None and P['_n'] != ETAT[P.get('_k', 'n')]:
        raise Abandon()


def num(x):
    """Nombre saisi : 17.5, 17,5 ou un petit calcul (35/2, (80-6)/2...)."""
    try:
        return float(x)
    except (TypeError, ValueError):
        pass
    try:
        return float(calcule(str(x).replace(',', '.')))
    except Exception:
        return 0.0


OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
       ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def calcule(txt):
    """Calcul simple et sur : nombres, + - * / ( ) et pi, rien d'autre."""
    def ev(n):
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub,
                                                            ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) \
                else ev(n.operand)
        if isinstance(n, ast.Name) and n.id.lower() == 'pi':
            return math.pi
        if type(n).__name__ in ('Num', 'Constant'):
            v = n.value if hasattr(n, 'value') else n.n
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return v
        raise ValueError('calcul non compris')
    return ev(ast.parse(txt.strip(), mode='eval').body)


def point(c, u):
    """(r, z, direction phi) a l'abscisse u (mm) du troncon c.
    Normale sortante = (sin phi, -cos phi), a droite du sens de
    parcours (on parcourt le profil matiere a gauche)."""
    p0, sg, rho = c['phi'], c['sg'], c['rho']
    if not sg or rho < E:
        return (c['r'] + u * math.cos(p0), c['z'] + u * math.sin(p0), p0)
    p = p0 + sg * u / rho
    return (c['r'] + sg * rho * (math.sin(p) - math.sin(p0)),
            c['z'] - sg * rho * (math.cos(p) - math.cos(p0)), p)


def couper(c, cut, cv, umax):
    """1re abscisse u (0..umax) ou la forme c atteint z = cv (cut 'z')
    ou r = cv (cut 'r'). Balayage puis dichotomie ; None si jamais."""
    i = 1 if cut == 'z' else 0

    def f(u):
        return point(c, u)[i] - cv
    a, fa = 0., f(0.)
    for q in range(1, 401):
        b = umax * q / 400
        fb = f(b)
        if fa * fb <= 0:
            for _ in range(50):
                m = (a + b) / 2
                if fa * f(m) <= 0:
                    b = m
                else:
                    a, fa = m, f(m)
            return b
        a, fa = b, fb
    return None


def construire(segs, r, z, warn=None):
    """Enchaine les formes dans le plan (r, z), depart vers le haut.
    cyl : L>0 monte, L<0 descend.  plat : L>0 vers l'exterieur, L<0
    vers l'axe.  cone : angle a / axe.  arc : rayon |L|, angle balaye
    a (+ tourne vers l'axe = bombe, - vers l'exterieur = creux) ;
    inclinaison de depart 'inc' (deg / axe) sinon tangent.
    Arret 'cut' = 'z' ou 'r' : la forme est coupee des qu'elle atteint
    la hauteur ou le rayon 'cv' (la longueur / l'angle donne alors le
    sens et la limite de recherche)."""
    out, phi, s = [], math.pi / 2, 0.0
    for k, g in enumerate(segs, 1):
        t, L, a = g.get('t'), num(g.get('L')), num(g.get('a'))
        cut, cv = g.get('cut') or '', num(g.get('cv'))
        rho, sg, l = abs(L), (1 if a >= 0 else -1), abs(L)
        if t == 'arc':
            if str(g.get('inc', '')).strip():
                phi = math.radians(90 - num(g.get('inc')))
            if cut and not a:
                a = 360.                      # recherche sur un tour
            l = rho * math.radians(abs(a))
        else:
            sg = 0
            phi = math.radians({'cyl': 90, 'plat': 0}.get(t, 90 - a)
                               + (180 if L < 0 else 0))
        c = dict(r=r, z=z, phi=phi, rho=rho, sg=sg, l=l, s=s, k=k, g=g)
        if cut in ('z', 'r') and (t != 'arc' or rho > E):
            u = couper(c, cut, cv, l if t == 'arc' else 1e5)
            if u is None:
                if warn is not None:
                    warn.append('forme %d : %s = %g jamais atteint'
                                % (k, cut, cv))
            else:
                c['l'] = u
        out.append(c)
        r, z, phi = point(c, c['l'])
        if t == 'arc':
            phi = c['phi'] + (sg * c['l'] / rho if rho > E
                              else math.radians(a))
        c['pf'] = phi                         # direction en fin de forme
        s += c['l']
    return out


def trace(tron):
    """Polyligne du profil (r, z) pour la vue en coupe."""
    pts = []
    for c in tron:
        n = 2 + (int(c['l'] / max(c['rho'], E) * 20) if c['sg'] else 0)
        pts += [[round(v, 4) for v in point(c, c['l'] * q / (n - 1))[:2]]
                for q in range(n)]
    return pts


NB = r'-?\d+(?:\.\d+)?'
PLAGE = re.compile(r'(%s)(?:-(%s))?' % (NB, NB))
LISTE = re.compile(r'%s(?:-%s)?(?:,%s(?:-%s)?)*' % ((NB,) * 4))


def lire_regles(txt):
    """Une ligne = une regle. Une bille est supprimee si elle remplit
    TOUTES les conditions d'au moins une ligne. Conditions possibles :
      R2,5-7  rangees           C1-4    billes (rang dans la rangee)
      A30-90  angle en degres   Z10-20  hauteur du centre (mm)
      F2      forme n.2 du profil
      K3      1 rangee sur 3 (3,6,9..) ; K3+1 -> rangees 1,4,7..
      J2      1 bille sur 2 dans chaque rangee (meme syntaxe que K)
    Tout ce qui suit # est un commentaire."""
    regles, err = [], []
    for no, ligne in enumerate(txt.splitlines(), 1):
        r = {}
        for tok in ligne.split('#')[0].upper().split():
            k, v = tok[0], tok[1:]
            m = re.fullmatch(r'(\d+)(?:\+(\d+))?', v)
            if k in 'KJ' and m and int(m.group(1)) > 0:
                r[k] = (int(m.group(1)), int(m.group(2) or 0))
            elif k in 'RCAZF' and LISTE.fullmatch(v):
                r[k] = [(float(a), float(b or a))
                        for a, b in PLAGE.findall(v)]
            else:
                err.append('ligne %d : "%s" non compris' % (no, tok))
        if r:
            regles.append(r)
    return regles, err


def dans(v, plages, angle=False):
    """v est-il dans une des plages ? (angles : gere le passage 360/0)"""
    for a, b in plages:
        if angle:
            if abs(b - a) >= 360 - E:
                return True
            a, b = a % 360, b % 360
            if a > b and (v >= a - E or v <= b + E):
                return True
        else:
            a, b = min(a, b), max(a, b)
        if a - E <= v <= b + E:
            return True
    return False


def touche(regle, v):
    """La bille v = {'R','C','A','Z','F'} remplit-elle la regle ?"""
    for k, c in regle.items():
        if k in 'KJ':
            x = v['R' if k == 'K' else 'C']
            if x % c[0] != c[1] % c[0]:
                return False
        elif not dans(v[k], c, k == 'A'):
            return False
    return True


# ==== SECTION 2/5 : OPTIMISATION (maximum de billes) =================
def centres(tron, e, h):
    """Courbe parcourue par les centres des billes (profil decale de e
    le long de la normale), echantillonnee tous les h mm, coins
    saillants arrondis. Renvoie [(r, z, s, forme)] et le s de debut de
    chaque forme."""
    C, debuts, phi = [], [], None

    def ajoute(r, z, k):
        s = C[-1][2] + math.hypot(r - C[-1][0], z - C[-1][1]) if C else 0.
        C.append((r, z, s, k))

    def tourne(r, z, p0, dp, k):          # arc de rayon |e| sur un coin
        if dp * e > E:
            n = int(abs(dp * e) / h) + 2
            for q in range(1, n):
                f = p0 + dp * q / n
                ajoute(r + e * math.sin(f), z - e * math.cos(f), k)
    for c in tron:
        if phi is not None:
            tourne(c['r'], c['z'], phi,
                   (c['phi'] - phi + math.pi) % (2 * math.pi) - math.pi,
                   c['k'])
        debuts.append(C[-1][2] if C else 0.)
        if c['sg'] and c['rho'] < E:          # arc de rayon nul = coin
            tourne(c['r'], c['z'], c['phi'], c['pf'] - c['phi'], c['k'])
        else:
            lc = c['l'] * (1 + abs(e) / c['rho'] if c['sg'] else 1)
            n = int(lc / h) + 1
            for q in range(n + 1):
                r, z, ph = point(c, c['l'] * q / n)
                ajoute(r + e * math.sin(ph), z - e * math.cos(ph), c['k'])
        phi = c['pf']
    return C, debuts


def dist_profil(tron, r, z):
    """Distance (plan r, z) entre un centre de bille et le profil."""
    dm = float('inf')
    for c in tron:
        for u in (0, c['l']):                 # extremites
            pr, pz, _ = point(c, u)
            dm = min(dm, math.hypot(r - pr, z - pz))
        if c['l'] < E:
            continue
        if c['sg'] and c['rho'] > E:          # arc : projection angulaire
            sg, rho, p0 = c['sg'], c['rho'], c['phi']
            vr = r - c['r'] + sg * rho * math.sin(p0)
            vz = z - c['z'] - sg * rho * math.cos(p0)
            p = math.atan2(sg * vr, -sg * vz)
            if (sg * (p - p0)) % (2 * math.pi) * rho <= c['l'] + E:
                dm = min(dm, abs(math.hypot(vr, vz) - rho))
        else:                                 # segment : projection
            u = (r - c['r']) * math.cos(c['phi']) + \
                (z - c['z']) * math.sin(c['phi'])
            if 0 <= u <= c['l']:
                pr, pz, _ = point(c, u)
                dm = min(dm, math.hypot(r - pr, z - pz))
    return dm


def m_max(r, g):
    """Nombre maxi de billes sur un cercle de rayon r (corde >= g)."""
    if r < E or g >= 2 * r:
        return 1
    return max(1, int(math.pi / math.asin(g / (2 * r)) + 1e-9))


def ecart(A, B):
    """Distance mini entre billes de deux rangees regulieres A et B
    (r, z, m, phase) : l'ecart angulaire mini vaut au plus pi/ppcm."""
    pas = 2 * math.pi / (A[2] * B[2] // math.gcd(A[2], B[2]))
    t = (A[3] - B[3]) % pas
    dl = min(t, pas - t)
    return math.sqrt(max(0., A[0] ** 2 + B[0] ** 2 + (A[1] - B[1]) ** 2
                         - 2 * A[0] * B[0] * math.cos(dl)))


def angles(phi, m, a0, span):
    """Angles (deg) d'une rangee reguliere, limites au secteur."""
    out = []
    for j in range(m):
        t = math.degrees(phi + 2 * math.pi * j / m) % 360
        if span >= 360 - E or (t - a0) % 360 <= span + E:
            out.append(t)
    return out


def optimiser(tron, e, g, a0, span, marge, chk, P, essais=5):
    """Glouton multi-departs : on avance le long de la courbe des
    centres ; pour chaque nouvelle rangee on teste plusieurs nombres de
    billes (maxi, maxi-1, maxi-2, meme nombre que la rangee d'avant) et
    on garde celui qui donne le plus de billes par mm d'avancee. La
    phase de chaque rangee est decalee au mieux (quinconce optimale).
    Contraintes : centres a g mm au moins (g = diametre + jeu), bille
    hors matiere si chk (verifie dans le plan de coupe r, z)."""
    h = g / 25
    C, debuts = centres(tron, e, h)

    def nb(R):                                # billes dans le secteur
        return R[2] if span >= 360 - E else len(angles(R[3], R[2], a0,
                                                        span))
    S = [c[2] for c in C]
    aire = sum(math.pi * abs(a[0] + b[0]) * (b[2] - a[2])
               for a, b in zip(C, C[1:])) * min(span, 360) / 360
    if aire / (0.866 * g * g) > MAXB:         # estimation avant calcul
        raise Trop()
    fin, ea = S[-1] - marge, abs(e)
    tol = h * h / (2 * ea) + 1e-6 if ea > E else 0  # fleche des cordes

    def pos(s):
        i = min(max(bisect.bisect_left(S, s), 1), len(S) - 1)
        a, b = C[i - 1], C[i]
        f = 0 if b[2] - a[2] < E else (s - a[2]) / (b[2] - a[2])
        return a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), b[3]

    def essai(depart):
        rangs, grille = [], {}

        def phase(m):
            if not rangs:
                return math.radians(a0)
            A = rangs[-1]
            return A[3] + math.pi / (m * A[2] // math.gcd(m, A[2]))

        def ok(r, z, m):
            if r < -E or m > m_max(r, g) or \
                    (chk and dist_profil(tron, r, z) < ea - tol):
                return False
            X, Z, R = int(math.floor(r / g)), int(math.floor(z / g)), \
                (r, z, m, phase(m))
            return all(ecart(R, B) >= g - 1e-9 for i in (-1, 0, 1)
                       for j in (-1, 0, 1)
                       for B in grille.get((X + i, Z + j), ()))

        def cherche(s, choix):                # 1re position valide
            avant = None
            while s <= fin + E:
                veille(P)
                r, z, k = pos(s)
                m = choix(r)
                if m >= 1 and ok(r, z, m):
                    if avant is not None:     # affinage par dichotomie
                        lo = avant
                        for _ in range(12):
                            mi = (lo + s) / 2
                            if ok(*pos(mi)[:2], m):
                                s = mi
                            else:
                                lo = mi
                    r, z, k = pos(s)
                    return (r, z, m, phase(m), s, k)
                avant, s = s, s + h
            return None
        choix = [lambda r: m_max(r, g), lambda r: m_max(r, g) - 1,
                 lambda r: m_max(r, g) - 2,
                 lambda r: rangs[-1][2] if rangs else 0]
        R = cherche(depart, choix[0])
        while R:
            rangs.append(R)
            grille.setdefault((int(math.floor(R[0] / g)),
                               int(math.floor(R[1] / g))), []).append(R)
            best = None
            for ch in choix:
                N = cherche(R[4] + h / 5, ch)
                if N:
                    sc = nb(N) / (N[4] - R[4])
                    if best is None or sc > best[0] + E:
                        best = (sc, N)
            R = best and best[1]
        return rangs
    meilleur = max((essai(marge + q * g / essais) for q in range(essais)),
                   key=lambda L: sum(nb(R) for R in L))
    return [(R[0], R[1], R[4], R[5], angles(R[3], R[2], a0, span))
            for R in meilleur], debuts


# ==== SECTION 3/5 : CALCUL DES BILLES ET FICHIER .PTS ================
def lim(g, k, defaut):
    """Valeur du champ k, ou defaut si le champ est vide."""
    v = g.get(k)
    return num(v) if v is not None and str(v).strip() else defaut


def nervures(P, rangs, d):
    """Nervures : bandes de matiere repetees n fois sur le tour a partir de
    l'angle a, limitees en hauteur (z1..z2) et en rayon (r1..r2), vide =
    sans limite, avec un jeu j autour. L'epaisseur passe de t (debut, cote
    bas du profil) a t2 (fin, cote haut) le long du profil.
    Renvoie [(angles, j, z1, z2, r1, r2, s1, s2, t1, t2, trace)] ; trace =
    [(s, r, z, demi-epaisseur)] le long des rangees (sert au dessin)."""
    R = sorted((s, rc, zc) for rc, zc, s, k, ang in rangs)
    out = []
    for g in P.get('nerv') or []:
        t1, n = num(g.get('t')), int(num(g.get('n')))
        t2 = lim(g, 't2', t1)
        if min(t1, t2) < 0 or max(t1, t2) <= 0 or n <= 0 or not R:
            continue
        z1, z2 = sorted((lim(g, 'z1', -1e18), lim(g, 'z2', 1e18)))
        r1, r2 = sorted((lim(g, 'r1', 0.), lim(g, 'r2', 1e18)))

        def dedans(r, z):
            return z1 - E <= z <= z2 + E and r1 - E <= r <= r2 + E
        tr = []
        for i, (s, r, z) in enumerate(R):
            if i:                             # entree / sortie de la zone
                s0, r0, z0 = R[i - 1]
                for f in sorted((L - v0) / (v1 - v0) for v0, v1, L in (
                        (z0, z, z1), (z0, z, z2), (r0, r, r1), (r0, r, r2))
                        if (v0 - L) * (v1 - L) < 0):
                    p = (s0 + f * (s - s0), r0 + f * (r - r0),
                         z0 + f * (z - z0))
                    if dedans(p[1], p[2]):
                        tr.append(p)
            if dedans(r, z):
                tr.append((s, r, z))
        ep = (tr[0][0], tr[-1][0]) if tr else (0., 0.)
        if tr and dedans(R[0][1], R[0][2]):   # bout de piece : + d/2
            tr.insert(0, (tr[0][0] - d / 2,) + tr[0][1:])
        if tr and dedans(R[-1][1], R[-1][2]):
            tr.append((tr[-1][0] + d / 2,) + tr[-1][1:])
        ep += (t1, t2)
        out.append(([(num(g.get('a')) + 360. * q / n) % 360 for q in range(n)],
                    max(num(g.get('j')), 0), z1, z2, r1, r2) + ep +
                   ([(p[0], p[1], p[2], epaisseur(p[0], *ep) / 2)
                     for p in tr],))
    return out


def epaisseur(s, s1, s2, t1, t2):
    """Epaisseur de la nervure a l'abscisse s du profil (debut -> fin)."""
    f = 0. if s2 - s1 < E else min(1., max(0., (s - s1) / (s2 - s1)))
    return t1 + f * (t2 - t1)


def sur_nervure(rc, t, zc, s, d, nerv):
    """La bille (rayon des centres rc, angle t, hauteur zc, abscisse s)
    touche-t-elle une nervure ? Distance 3D du centre au pave de la
    nervure (dans son plan : u le long du rayon, w de cote) < d/2 + jeu."""
    for angles, j, z1, z2, r1, r2, s1, s2, t1, t2, tr in nerv:
        h = epaisseur(s, s1, s2, t1, t2) / 2
        dz = max(0., z1 - zc, zc - z2)
        for a in angles:
            da = math.radians(t - a)
            u, w = rc * math.cos(da), abs(rc * math.sin(da))
            du, dw = max(0., r1 - u, u - r2), max(0., w - h)
            if du * du + dw * dw + dz * dz < (d / 2 + j) ** 2 - E:
                return True
    return False


# Permutation circulaire (repere direct conserve) selon l'axe choisi
AXES = {'Z': lambda x, y, z: (x, y, z), 'X': lambda x, y, z: (z, x, y),
        'Y': lambda x, y, z: (y, z, x)}
VOISINS = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1)
           for c in (-1, 0, 1)]


def contacts(pts, d):
    """Nombre de chevauchements et distance mini entre centres
    (grille 3D de pas 2d : on ne compare que les cases voisines)."""
    grille, n, dmin = {}, 0, None
    for p in pts:
        k = tuple(int(math.floor(q / (2 * d))) for q in p)
        for dk in VOISINS:
            for o in grille.get(tuple(a + b for a, b in zip(k, dk)), ()):
                l = math.sqrt(sum((a - b) ** 2 for a, b in zip(p, o)))
                dmin = l if dmin is None else min(dmin, l)
                n += l < d - E
        grille.setdefault(k, []).append(p)
    return n, dmin


def calcul(P):
    """Une bille = [rangee, numero, angle, s, hauteur, rayon, etat,
    X, Y, Z, forme]. Etat : 0 gardee, 1 enlevee par regle,
    2 enlevee au clic, 3 remise au clic, 4 enlevee par une nervure."""
    def g(k):
        return num(P.get(k))
    d, pt, a0 = g('d'), g('pt'), g('a0')
    if d <= 0 or not P.get('segs'):
        return {'billes': [], 'err': ['diametre > 0 et 1 forme minimum']}
    span = min(g('span') or 360, 360)
    plein = span >= 360 - E
    e = (d / 2 - g('p')) * (-1 if P.get('side') == 'int' else 1)
    regles, err = lire_regles(P.get('regles', ''))
    warn, rangs, info = [], [], ''
    tron = construire(P['segs'], g('r0'), g('z0'), warn)
    if P.get('mode') == 'opt':               # placement optimise
        rangs, debuts = optimiser(tron, e, d + max(g('jeu'), 0), a0, span,
                                  max(g('marge'), 0), d / 2 - g('p') > E,
                                  P)
        info = 'Optimisation : %d rangees, jeu mini impose %.3g mm' % (
            len(rangs), max(g('jeu'), 0))
    else:                                     # placement manuel
        debuts, der, tot = [c['s'] for c in tron], None, 0
        for c in tron:
            G = c['g']
            nr, ps, s0 = int(num(G.get('nr'))), num(G.get('ps')), \
                num(G.get('s0'))
            if nr <= 0:                       # remplir toute la forme
                nr = int(math.floor((c['l'] - s0) / ps + E)) + 1 \
                    if ps > 0 else 1
            for u in (s0 + q * ps for q in range(nr)):
                if u < -E or u > c['l'] + E:
                    warn.append('forme %d : rangee hors forme ignoree'
                                % c['k'])
                    continue
                r, z, ph = point(c, u)
                rc, zc = r + math.sin(ph) * e, z - math.cos(ph) * e
                if der and abs(rc - der[0]) + abs(zc - der[1]) < 1e-4:
                    continue                  # deja posee (jonction)
                der = (rc, zc)
                if rc <= E:
                    warn.append('forme %d : rang\u00e9e sur l\'axe '
                                'ignor\u00e9e' % c['k'])
                    continue
                m = int(num(G.get('n')))
                if m <= 0:                    # nb de billes auto
                    m = int(2 * math.pi * rc * span / 360 // pt) + \
                        (not plein) if pt > 0 else 1
                m = max(m, 1)
                tot = tot + m if rangs else m
                if tot > MAXB:
                    raise Trop()
                da = 360 / m if plein else span / max(m - 1, 1)
                t0 = a0 + (da / 2 if P.get('q') and len(rangs) % 2 else 0)
                rangs.append((rc, zc, c['s'] + u, c['k'],
                              [(t0 + j * da) % 360 for j in range(m)]))
    man, billes, nerv, nn = set(P.get('man', [])), [], nervures(P, rangs,
                                                                d), 0
    if sum(len(R[4]) for R in rangs) > MAXB:
        raise Trop()
    proj_axe = AXES.get(P.get('axe'), AXES['Z'])
    for i, (rc, zc, s, k, ang) in enumerate(rangs, 1):
        veille(P)
        for j, t in enumerate(ang, 1):
            v = {'R': i, 'C': j, 'A': t, 'Z': zc, 'F': k}
            st = int(any(touche(rg, v) for rg in regles))
            if '%d:%d' % (i, j) in man:
                st = 3 if st else 2
            if nerv and sur_nervure(rc, t, zc, s, d, nerv):
                st, nn = 4, nn + 1            # sous une nervure
            a = math.radians(t)
            xyz = proj_axe(rc * math.cos(a), rc * math.sin(a), zc)
            billes.append([i, j, round(t, 4), round(s, 4), round(zc, 4),
                           round(rc, 4), st] + [round(w, 6) for w in xyz]
                          + [k])
    pts = [b[7:10] for b in billes if b[6] in (0, 3)]
    n, dmin = contacts(pts, d)
    if dmin is not None:
        info += ('\n' if info else '') + ('Distance mini entre 2 centres : '
                 '%.4g mm \u2192 dans Creo, une sph\u00e8re de rayon %.4g mm '
                 'maxi ne touche pas sa voisine (bille choisie : rayon %.4g)'
                 % (dmin, dmin / 2, d / 2))
    rr = [b[5] for b in billes if b[6] in (0, 3)]
    if rr:                                    # pour verifier dans Creo
        info += ('\n' if info else '') + ('Rayon des centres : %s mm '
            '(\u00d8 %s), distance axe \u2192 centre des billes' % ((
                '%.4g' % rr[0], '%.4g' % (2 * rr[0])) if max(rr) - min(rr)
                < 1e-4 else ('%.4g \u00e0 %.4g' % (min(rr), max(rr)),
                             '%.4g \u00e0 %.4g' % (2 * min(rr), 2 * max(rr)))))
    if nerv:
        info += ('\n' if info else '') + '%d nervure(s) : %d billes ' \
            'enlev\u00e9es' % (sum(len(N[0]) for N in nerv), nn)
    if len(pts) > 30000:
        warn.append('plus de 30000 points : limite d\'import Creo')
    return {'billes': billes, 'err': err, 'warn': sorted(set(warn)),
            'unite': 'in' if P.get('unite') == 'in' else 'mm',
            'nerv': [{'a': N[0], 'pts': [[round(v, 4) for v in p]
                                         for p in N[-1]]} for N in nerv],
            'info': info, 'chev': n,
            'jeu': None if dmin is None else round(dmin - d, 4),
            'prof': trace(tron), 'bornes': [[round(c['r'], 4),
            round(c['z'], 4), round(s, 4)] for c, s in zip(tron, debuts)]}


def contact(P):
    """Calculateur : deux billes de diametre d (+ jeu j) qui se touchent,
    centres sur un cercle de rayon R. N optionnel (billes par rangee)."""
    d, R, j, N = (num(P.get(k)) for k in ('d', 'R', 'j', 'N'))
    g, N = d + max(j, 0), int(N)
    if d <= 0 or R <= 0:
        return {'err': 'Diam\u00e8tre et rayon des centres doivent \u00eatre > 0.'}
    if g > 2 * R:
        return {'err': 'Deux billes ne tiennent pas sur ce cercle : il faut'
                ' un rayon des centres d\'au moins %.4g mm.' % (g / 2)}
    th = 2 * math.degrees(math.asin(g / (2 * R)))   # angle au contact
    nmax = m_max(R, g)
    n = N if N > 0 else nmax

    def corde(k):
        return 2 * R * math.sin(math.pi / k) if k > 1 else float('inf')
    res = [['Angle entre 2 billes qui se touchent', th, '\u00b0'],
           ['Billes maxi sur ce cercle', nmax, ''],
           ['Pas angulaire avec %d billes' % nmax, 360 / nmax, '\u00b0'],
           ['Jeu r\u00e9el entre billes avec %d billes' % nmax,
            corde(nmax) - d, 'mm'],
           ['Rayon des centres pour %d billes jointives' % (nmax + 1),
            g / (2 * math.sin(math.pi / (nmax + 1))), 'mm']]
    if N > 0:
        res += [['Rayon des centres pour %d billes jointives' % N,
                 g / (2 * math.sin(math.pi / N)) if N > 1 else 0, 'mm'],
                ['Jeu entre billes avec %d billes sur R' % N,
                 corde(N) - d, 'mm']]
    dq = 2 * R * math.sin(math.pi / (2 * n))        # decalage en quinconce
    res += [['Pas entre 2 rang\u00e9es align\u00e9es qui se touchent', g, 'mm'],
            ['Pas entre 2 rang\u00e9es en quinconce (%d billes)' % n,
             math.sqrt(max(0., g * g - dq * dq)), 'mm']]
    if N > nmax:
        res.append(['Attention : %d billes se chevauchent sur ce cercle'
                    % N, None, ''])
    return {'res': [[t, None if v is None else round(v, 4), u]
                    for t, v, u in res]}


def creo(P):
    """Ajout rapide : transforme une mesure de surface Creo en forme du
    profil, ajoutee en haut a partir de la fin actuelle du profil.
      cyl  : diametre D + longueur L ou aire A (L = A / (pi D))
      cone : diametres D1, D2 (ordre libre) + hauteur H ou aire A
      plan : diametres Di (interieur), De (exterieur)
      sph  : rayon R, aire A de la zone, centre X Y Z
    Renvoie la forme, le nouveau rayon de depart si le profil etait vide,
    un resume et des avertissements."""
    m, warn = P.get('creo') or {}, []
    t = m.get('t')

    def v(k):
        return num(m.get(k))

    def donne(k):
        return str(m.get(k, '')).strip() != ''
    tron = construire(P.get('segs') or [], num(P.get('r0')), num(P.get('z0')))
    vide, r0 = not tron, None
    r, z = (num(P.get('r0')), num(P.get('z0'))) if vide else \
        point(tron[-1], tron[-1]['l'])[:2]
    sens = -1 if m.get('sens') == 'bas' else 1
    depuis = 'Fin actuelle du profil : \u00d8%.4g, z = %.4g' % (2 * r, z) \
        if not vide else 'Profil vide : cette surface sera la premi\u00e8re.'

    def verifie(R):                         # la surface part-elle d'ici ?
        if not vide and abs(R - r) > 0.01:
            warn.append('Attention : le profil finit au \u00d8 %.4g, cette '
                        'surface commence au \u00d8 %.4g. Il manque '
                        'peut-\u00eatre une surface entre les deux.'
                        % (2 * r, 2 * R))

    def erreur(txt):
        return {'err': txt, 'depuis': depuis}
    if t == 'cyl':
        D = v('D')
        if D <= 0:
            return erreur('Indique le diam\u00e8tre.')
        if donne('L'):
            L = abs(v('L'))
        elif donne('A'):
            L = v('A') / (math.pi * D)
        else:
            return erreur('Indique la longueur ou l\'aire.')
        if vide:
            r0 = D / 2
        verifie(D / 2)
        seg = dict(t='cyl', L=sens * L, a=0)
        txt = 'Cylindre \u00d8%.4g, longueur %.4g mm' % (D, L)
    elif t == 'cone':
        R1, R2 = v('D1') / 2, v('D2') / 2
        if R1 <= 0 and R2 <= 0:
            return erreur('Indique les deux diam\u00e8tres.')
        if not vide and abs(R2 - r) < abs(R1 - r):
            R1, R2 = R2, R1                 # on part du diametre le + proche
        if vide:
            r0 = R1
        verifie(R1)
        dr = R2 - (R1 if vide else r)
        if donne('H'):
            L = math.hypot(v('H'), dr)
        elif donne('A'):
            if R1 + R2 <= 0:
                return erreur('Diam\u00e8tres nuls.')
            L = v('A') / (math.pi * (R1 + R2))
        else:
            return erreur('Indique la hauteur ou l\'aire.')
        if L < abs(dr) - 1e-6 or L <= 0:
            return erreur('Aire ou hauteur trop petite pour ces deux '
                          'diam\u00e8tres : v\u00e9rifie les valeurs.')
        a = math.degrees(math.asin(max(-1., min(1., dr / L))))
        seg = dict(t='cone', L=sens * L, a=sens * a)
        txt = 'C\u00f4ne \u00d8%.4g \u2192 \u00d8%.4g, longueur %.4g mm, ' \
            'angle %.3g\u00b0' % (2 * R1, 2 * R2, L, a)
    elif t == 'plan':
        Ri, Re = sorted((v('Di') / 2, v('De') / 2))
        if Re <= 0:
            return erreur('Indique le diam\u00e8tre ext\u00e9rieur.')
        if vide:                             # disque du bas : de l'axe vers
            r0, dep, fin = Ri, Ri, Re        # l'exterieur
        else:
            dep, fin = (Re, Ri) if abs(r - Re) <= abs(r - Ri) else (Ri, Re)
            verifie(dep)
        seg = dict(t='plat', L=fin - (dep if vide else r), a=0)
        txt = 'Zone plate \u00d8%.4g \u2192 \u00d8%.4g' % (2 * dep, 2 * fin)
    elif t == 'sph':
        R, A = v('R'), v('A')
        if R <= 0 or A <= 0:
            return erreur('Indique le rayon sph\u00e9rique et l\'aire.')
        axe = {'Z': 'Z', 'X': 'X', 'Y': 'Y'}.get(P.get('axe'), 'Z')
        cz = v(axe)
        cr = math.hypot(*[v(k) for k in 'XYZ' if k != axe])
        if cr > 0.01:
            warn.append('Le centre est \u00e0 %.4g mm de l\'axe %s : ce '
                        'n\'est pas une sph\u00e8re centr\u00e9e sur l\'axe '
                        '(v\u00e9rifie l\'axe choisi dans l\'onglet Billes).'
                        % (cr, axe))
        h = A / (2 * math.pi * R)            # hauteur de la zone spherique
        if vide:
            if abs(z - cz) > R:
                return erreur('Profil vide : mets la hauteur de d\u00e9part '
                              'sur la sph\u00e8re.')
            r0 = r = math.sqrt(R * R - (z - cz) ** 2)
        elif abs(math.hypot(r, z - cz) - R) > 0.01:
            warn.append('Attention : la fin du profil est \u00e0 %.3g mm de '
                        'cette sph\u00e8re (centre ou surface pr\u00e9c\u00e9'
                        'dente \u00e0 v\u00e9rifier).'
                        % abs(math.hypot(r, z - cz) - R))
        q = (z + sens * h - cz) / R
        if abs(q) > 1 + 1e-9:
            return erreur('Aire trop grande pour ce rayon \u00e0 partir de '
                          'la fin du profil (zone de %.4g mm de haut).' % h)
        t0 = math.atan2(z - cz, r)
        dt = math.asin(max(-1., min(1., q))) - t0
        if abs(dt) < 1e-9:
            return erreur('Zone sph\u00e9rique nulle.')
        p0 = t0 + math.copysign(math.pi / 2, dt)   # tangente au depart
        seg = dict(t='arc', L=R, a=round(math.degrees(dt), 6),
                   inc=round(90 - math.degrees(p0), 6))
        txt = 'Sph\u00e8re R%.4g, zone de %.4g mm de haut, arc de %.4g\u00b0' \
            % (R, h, math.degrees(dt))
    else:
        return erreur('Type de surface inconnu.')
    for k in ('L', 'a'):
        seg[k] = round(seg[k], 6)
    segs = list(P.get('segs') or []) + [seg]
    T = construire(segs, num(P.get('r0')) if r0 is None else r0,
                   num(P.get('z0')))
    rf, zf, _ = point(T[-1], T[-1]['l'])
    return {'seg': seg, 'r0': None if r0 is None else round(r0, 6),
            'txt': txt + ' \u2192 fin au \u00d8%.4g, z = %.4g' % (2 * rf, zf),
            'depuis': depuis, 'warn': warn}


def fichier_pts(res):
    """Fichier .pts : 'X Y Z' par ligne, billes gardees uniquement, en mm
    ou en pouces (modele Creo en pouces). Creo : Point > Offset Coordinate
    System > repere > Import."""
    k = 25.4 if res.get('unite') == 'in' else 1.
    return ''.join('%.6f %.6f %.6f\n' % tuple(v / k for v in b[7:10])
                   for b in res['billes'] if b[6] in (0, 3))


# ==== SECTION 3 bis : BETA 3D, BILLES ENTRE DEUX PAROIS ==============
PROGRES = {}                              # avancement du calcul 3D en cours
CACHE3D = {'cle': None, 'pts': None, 'info': None, 'W': None}  # memoire
GEO3D = ('d', 'jeu', 'jp', 'di', 'di2', 'de', 'de2', 'z0', 'h')


def parois(P):
    """Les deux parois de revolution (cylindre, ou cone si le diametre du
    haut differe de celui du bas ; vide en haut = meme diametre) et ce
    qu'elles laissent aux CENTRES des billes : rayon mini A(z), rayon maxi
    B(z), hauteurs zmin..zmax. Distance au cone mesuree perpendiculairement
    a la paroi (d'ou le facteur racine(1 + pente^2))."""
    d, jp = num(P.get('d')), max(num(P.get('jp')), 0)
    z0, H = num(P.get('z0')), num(P.get('h'))
    ib = abs(num(P.get('di'))) / 2
    ih = abs(lim(P, 'di2', 2 * ib)) / 2
    eb = abs(num(P.get('de'))) / 2
    eh = abs(lim(P, 'de2', 2 * eb)) / 2
    if ib + ih > eb + eh:                     # ordre libre
        ib, ih, eb, eh = eb, eh, ib, ih
    c = d / 2 + jp
    pi_ = (ih - ib) / H if H > 0 else 0.
    pe = (eh - eb) / H if H > 0 else 0.
    ci, ce = c * math.sqrt(1 + pi_ * pi_), c * math.sqrt(1 + pe * pe)
    dedans = ib > 0 or ih > 0                 # cylindre interieur present

    def A(z):
        return ib + pi_ * (z - z0) + ci if dedans else 0.

    def B(z):
        return eb + pe * (z - z0) - ce
    vol = math.pi * H / 3 * ((eb * eb + eb * eh + eh * eh) -
                             (ib * ib + ib * ih + ih * ih))
    return dict(A=A, B=B, zmin=z0 + c, zmax=z0 + H - c, vol=vol, d=d,
                piece=[ib, ih, eb, eh, z0, H])


def entre_parois(P):
    """BETA : remplit de billes (plusieurs couches) le volume entre deux
    parois coaxiales : cylindres / cones (forme 'simple') ou profils
    quelconques (forme 'libre'). Le placement (long) est garde en memoire :
    changer un retrait ou cliquer une bille ne le refait pas."""
    t0 = time.time()
    jeu = max(num(P.get('jeu')), 0)
    libre = P.get('forme') == 'libre'
    if libre:
        cle = json.dumps(['libre'] + [P.get(k) for k in (
            'd', 'jeu', 'jp', 'pint', 'pext', 'entree')], sort_keys=True)
    else:
        cle = json.dumps([num(P.get(k)) if k not in ('di2', 'de2') else
                          str(P.get(k, '')).strip() for k in GEO3D])
    repris = CACHE3D['cle'] == cle
    if repris:
        W = CACHE3D['W']
    else:
        if libre:
            if num(P.get('d')) <= 0:
                return {'err': 'Indique le diamètre des billes (plus grand '
                        'que 0).'}
            W = forme_libre(P, num(P.get('d')) + jeu)
            if 'err' in W:
                return W
        else:
            W, H = parois(P), num(P.get('h'))
            zs = (W['zmin'], (W['zmin'] + W['zmax']) / 2, W['zmax'])
            if W['d'] <= 0 or W['piece'][2] + W['piece'][3] <= 0 or H <= 0:
                return {'err': 'Indique le Ø extérieur, la hauteur et le '
                        'diamètre des billes (plus grands que 0).'}
            if W['zmax'] < W['zmin'] - E or all(
                    W['B'](z) < W['A'](z) - E for z in zs):
                return {'err': 'Les billes ne rentrent pas : espace trop '
                        'petit pour ce diamètre (et ces jeux).'}
        if W['vol'] * 0.75 / (math.pi * W['d'] ** 3 / 6) > MAXB:
            raise Trop()
        PROGRES.clear()
        g = W['d'] + jeu
        if libre:
            essais = essais_libres(W, g, P)
        else:
            essais = []
            for nom, sens in (('couches depuis l\'extérieur', -1),
                              ('couches depuis l\'intérieur', 1)):
                essais.append((nom, [
                    (r * math.cos(ph + 2 * math.pi * j / m),
                     r * math.sin(ph + 2 * math.pi * j / m), z, k)
                    for r, z, m, ph, k in coques(W, g, sens, P)
                    for j in range(m)]))
            essais.append(('empilement compact', max(
                (reseau(W, g, ox * g, oy * g, rot, P)
                 for ox, oy, rot in ((0, 0, 0), (.33, 0, .3), (0, .25, .7),
                                     (.5, .2, 1.1), (.15, .4, .15),
                                     (.4, .4, .5))), key=len)))
        meth, pts = max(essais, key=lambda x: len(x[1]))
        CACHE3D.update(cle=None, pts=pts, W=W, info=dict(
            methode=meth, essais=[[nom, len(p)] for nom, p in essais],
            temps_placement=round(time.time() - t0, 1)))
        CACHE3D['cle'] = cle                  # seulement si tout a abouti
    d, pts = W['d'], CACHE3D['pts']
    st = retraits3d(pts, P, d, W, cle if P.get('cle_man') == cle else None)
    garde = [p[:3] for p, s in zip(pts, st) if s in (0, 3)]
    n, dmin = contacts(garde, d)
    res = {'points': [[round(v, 5) for v in p[:3]] + [p[3], s]
                      for p, s in zip(pts, st)],
           'n': len(garde), 'total': len(pts), 'cle': cle, 'repris': repris,
           'couches': len({p[3] for p in pts}), 'chev': n,
           'jeu': None if dmin is None else round(dmin - d, 4),
           'dmin': None if dmin is None else round(dmin, 4),
           'taux': round(100 * len(garde) * math.pi * d ** 3 / 6 / W['vol'],
                         1) if W['vol'] > 0 else 0,
           'temps': round(time.time() - t0, 1), 'piece': W['piece'], 'd': d}
    if libre:
        res.update((k, W[k]) for k in ('contour', 'cercles', 'exclus',
                                       'nexclus', 'warn', 'hs'))
    res.update(CACHE3D['info'])
    return res


def retraits3d(pts, P, d, W, cle):
    """Etat de chaque bille : 0 gardee, 1 hors secteur, 2 enlevee au clic,
    3 remise au clic, 4 sous une nervure (epaisseur debut en bas, fin en
    haut). Les clics (numeros de billes) ne valent que pour le placement
    sur lequel ils ont ete faits."""
    a0, span = num(P.get('a0')), min(num(P.get('span')) or 360, 360)
    z0, H = W['piece'][4], W['piece'][5]
    nerv = []
    for g in P.get('nerv') or []:
        t1, n = num(g.get('t')), int(num(g.get('n')))
        t2 = lim(g, 't2', t1)
        if min(t1, t2) < 0 or max(t1, t2) <= 0 or n <= 0:
            continue
        z1, z2 = sorted((lim(g, 'z1', -1e18), lim(g, 'z2', 1e18)))
        r1, r2 = sorted((lim(g, 'r1', 0.), lim(g, 'r2', 1e18)))
        nerv.append(([(num(g.get('a')) + 360. * q / n) % 360
                      for q in range(n)], max(num(g.get('j')), 0), z1, z2,
                     r1, r2, max(z1, z0), min(z2, z0 + H), t1, t2, []))
    man = set()
    if cle:
        for i in P.get('man') or []:
            try:
                man.add(int(i))
            except (TypeError, ValueError):
                pass
    out = []
    for i, (x, y, z, k) in enumerate(pts):
        t = math.degrees(math.atan2(y, x)) % 360
        s = 1 if span < 360 - E and (t - a0) % 360 > span + E else 0
        if nerv and sur_nervure(math.hypot(x, y), t, z, z, d, nerv):
            s = 4
        elif i in man:
            s = 3 if s else 2
        out.append(s)
    return out


def coques(W, g, sens, P):
    """Couches qui suivent une paroi, de l'exterieur vers l'interieur
    (sens -1) ou l'inverse (sens 1). Les billes sont en anneaux reguliers
    (r, z, m, phase) : m billes au rayon r et a la hauteur z ; deux anneaux
    ne se chevauchent pas si ecart() >= g (calcul exact), donc tout se
    joue dans la coupe (r, z). Pour chaque couche, plusieurs ecartements
    sont essayes (couche plus ou moins emboitee dans la precedente) et on
    garde celui qui place le plus de billes par mm d'epaisseur.
    Renvoie [(r, z, m, phase, n de couche)]."""
    A, B, zmin, zmax = W['A'], W['B'], W['zmin'], W['zmax']
    h = g / 12                                # pas de recherche en hauteur
    grille, tout = {}, []

    def libre(r, z, m, ph, essai):
        T, X, Z = (r, z, m, ph), int(math.floor(r / g)), \
            int(math.floor(z / g))
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for U in grille.get((X + i, Z + j), ()):
                    if ecart(T, U) < g - 1e-9:
                        return False
        for U in reversed(essai):             # meme couche, rangees d'avant
            if z - U[1] >= g:
                break
            if ecart(T, U) < g - 1e-9:
                return False
        return True

    def phases(m, essai):
        out = []
        if essai:                             # quinconce avec la rangee d'avant
            p = essai[-1]
            out = [p[3] + math.pi / (m * p[2] // math.gcd(m, p[2])), p[3]]
        return out + [2 * math.pi / m * q / 8 for q in range(8)]

    def coque(f, k):                          # f(z) : rayon de la couche
        def rayon(z):
            r = f(z)
            if not A(z) - E <= r <= B(z) + E:
                return None
            return 0. if r < g / 2 and A(z) <= E else max(r, 0.)

        def maxi(r):
            return 1 if r < E else m_max(r, g)
        essai, z = [], zmin
        while z <= zmax + E:
            veille(P)
            trouve, zz = None, z
            while zz <= zmax + E and not trouve:
                r = rayon(zz)
                if r is not None:
                    M = maxi(r)
                    for m in ([M] if M <= 3 else [M, M - 1]):
                        for ph in phases(m, essai):
                            if libre(r, zz, m, ph, essai):
                                trouve = (r, m, ph)
                                break
                        if trouve:
                            break
                if not trouve:
                    zz += h
            if not trouve:
                break
            r, m, ph = trouve
            if zz > z + E:                    # affinage par dichotomie
                lo = max(z, zz - h)
                for _ in range(10):
                    mi = (lo + zz) / 2
                    rm = rayon(mi)
                    if rm is not None and m <= maxi(rm) and \
                            libre(rm, mi, m, ph, essai):
                        zz, r = mi, rm
                    else:
                        lo = mi
            essai.append((r, zz, m, ph, k))
            z = zz + h / 3
        return essai
    base, autre = (B, A) if sens < 0 else (A, B)
    pente = (base(zmax) - base(zmin)) / (zmax - zmin) if zmax > zmin else 0.
    fac, zm = math.sqrt(1 + pente * pente), (zmin + zmax) / 2

    def decale(o):
        return lambda z: base(z) + sens * o
    o, k, avant = 0., 0, base
    while True:
        if k == 0:
            cands = [(0., base, False)]
        else:
            cands = [(o + g * f * fac, decale(o + g * f * fac), False)
                     for f in (0.8, 0.866, 0.93, 1.0)]
            cands.append((None, autre, True))  # couche collee a l'autre paroi
        best = None
        for oo, f, fin in cands:
            ess = coque(f, k)
            n = sum(x[2] for x in ess)
            sc = n if k == 0 else n / max(abs(f(zm) - avant(zm)), g / 2)
            if n and (best is None or sc > best[0] + E):
                best = (sc, oo, f, fin, ess)
        if not best:
            break
        for U in best[4]:
            grille.setdefault((int(math.floor(U[0] / g)),
                               int(math.floor(U[1] / g))), []).append(U)
        tout += best[4]
        PROGRES.update(billes=sum(x[2] for x in tout), couche=k + 1,
                       passe=1 if sens < 0 else 2)
        if best[3]:
            break
        o, avant, k = best[1], best[2], k + 1
    return tout


def reseau(W, g, ox, oy, rot, P):
    """Empilement compact regulier (cubique a faces centrees : plans
    hexagonaux de pas g empiles en ABC tous les g*0.816), decale de (ox, oy)
    et tourne de rot, limite au volume. Ideal loin des parois."""
    A, B, zmin, zmax = W['A'], W['B'], W['zmin'], W['zmax']
    dz, out, c, s = g * math.sqrt(2. / 3), [], math.cos(rot), math.sin(rot)
    n = int(max(B(zmin), B(zmax)) / g) + 3
    k, z = 0, zmin
    while z <= zmax + E:
        veille(P)
        a, b = A(z) - E, B(z) + E
        sx, sy = ((0, 0), (g / 2, g / (2 * math.sqrt(3))),
                  (g, g / math.sqrt(3)))[k % 3]
        for j in range(-2 * n, 2 * n + 1):
            v = j * g * math.sqrt(3) / 2 + sy + oy
            for i in range(-2 * n, 2 * n + 1):
                u = (i + j / 2.) * g + sx + ox
                x, y = u * c - v * s, u * s + v * c
                if a <= math.hypot(x, y) <= b:
                    out.append((x, y, z, k))
        PROGRES.update(billes=len(out), passe=3)
        k, z = k + 1, z + dz
    return out


def pts_3d(res, P):
    """Fichier .pts du calcul 3D : billes gardees (axe et unite choisis)."""
    proj = AXES.get(P.get('axe'), AXES['Z'])
    k = 25.4 if P.get('unite') == 'in' else 1.
    return ''.join('%.6f %.6f %.6f\n' % tuple(v / k for v in proj(*p[:3]))
                   for p in res['points'] if p[4] in (0, 3))


# ==== SECTION 3 ter : BETA 3D, FORME LIBRE (profils quelconques) =====
class Bords(object):
    """Cotes du contour (r1, z1, r2, z2) dans la coupe : distance mini
    (cases de cote S, recherche en anneaux) et test interieur (rayon
    horizontal, cotes ranges par bandes de hauteur S)."""

    def __init__(self, cotes, S):
        self.S, self.c, self.cases, self.bandes = S, cotes, {}, {}
        q4 = S / 4
        for n, (r1, z1, r2, z2) in enumerate(cotes):
            k = int(math.hypot(r2 - r1, z2 - z1) / q4) + 1
            vus = set()
            for q in range(k + 1):            # points tous les S/4, +- S/4
                r, z = r1 + (r2 - r1) * q / k, z1 + (z2 - z1) * q / k
                for a in (-q4, q4):
                    for b in (-q4, q4):
                        vus.add((int(math.floor((r + a) / S)),
                                 int(math.floor((z + b) / S))))
            for c in vus:
                self.cases.setdefault(c, []).append(n)
            for b in range(int(math.floor(min(z1, z2) / S)),
                           int(math.floor(max(z1, z2) / S)) + 1):
                self.bandes.setdefault(b, []).append(n)
        cl = list(self.cases) or [(0, 0)]
        self.boite = (min(c[0] for c in cl), max(c[0] for c in cl),
                      min(c[1] for c in cl), max(c[1] for c in cl))

    def d2(self, r, z, n):
        r1, z1, r2, z2 = self.c[n]
        ur, uz = r2 - r1, z2 - z1
        L = ur * ur + uz * uz
        f = 0. if L < 1e-18 else max(0., min(1., ((r - r1) * ur +
                                                  (z - z1) * uz) / L))
        a, b = r - r1 - f * ur, z - z1 - f * uz
        return a * a + b * b

    def proche(self, r, z, s):
        """Un cote a moins de s ?"""
        S, s2 = self.S, s * s
        X, Z, k = int(math.floor(r / S)), int(math.floor(z / S)), \
            int(s / S) + 1
        for i in range(X - k, X + k + 1):
            for j in range(Z - k, Z + k + 1):
                for n in self.cases.get((i, j), ()):
                    if self.d2(r, z, n) < s2:
                        return True
        return False

    def dist(self, r, z):
        """Distance au cote le plus proche."""
        if not self.c:
            return 1e18
        S = self.S
        X, Z = int(math.floor(r / S)), int(math.floor(z / S))
        x0, x1, y0, y1 = self.boite
        kmax = max(X - x0, x1 - X, Z - y0, y1 - Z) + 1
        best, vus, k = 1e36, set(), 0
        while True:
            for i in range(-k, k + 1):
                for j in ((-k, k) if abs(i) < k else range(-k, k + 1)):
                    for n in self.cases.get((X + i, Z + j), ()):
                        if n not in vus:
                            vus.add(n)
                            best = min(best, self.d2(r, z, n))
            if best <= (k * S) ** 2 or k > kmax:
                return math.sqrt(best)
            k += 1

    def dedans(self, r, z):
        n = 0
        for q in self.bandes.get(int(math.floor(z / self.S)), ()):
            r1, z1, r2, z2 = self.c[q]
            if (z1 > z) != (z2 > z) and \
                    r1 + (z - z1) * (r2 - r1) / (z2 - z1) > r:
                n += 1
        return n % 2 == 1


def coupe_seg(a, b, c, d):
    """Les segments ab et cd se coupent-ils (hors extremites) ?"""
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    e = 1e-9
    return (o(a, b, c) * o(a, b, d) < -e and o(c, d, a) * o(c, d, b) < -e)


def forme_libre(P, g):
    """Volume entre deux profils de revolution quelconques (memes formes
    que la page principale : cylindre, cone, zone plate, arc), fermes en
    haut et en bas par un trait droit. Renvoie le contour, les tests de
    position des centres et la zone accessible depuis l'entree choisie :
    une poche derriere un passage plus etroit qu'une bille reste vide."""
    d, jp = num(P.get('d')), max(num(P.get('jp')), 0)
    c, warn = d / 2 + jp, []

    def profil(w, nom):
        tron = construire(w.get('segs') or [], abs(num(w.get('d0'))) / 2,
                          num(w.get('z0')), warn)
        pts = []
        for p in trace(tron):
            if not pts or math.hypot(p[0] - pts[-1][0],
                                     p[1] - pts[-1][1]) > 1e-7:
                pts.append((p[0], p[1]))
        jonctions = [point(t, 0)[:2] for t in tron] + \
            ([point(tron[-1], tron[-1]['l'])[:2]] if tron else [])
        return pts, jonctions
    wi, we = P.get('pint') or {}, P.get('pext') or {}
    Pe, Je = profil(we, 'ext')
    if len(Pe) < 2:
        return {'err': 'Paroi extérieure : ajoute au moins une forme.'}
    sans = bool(wi.get('aucune'))
    if sans:
        ferme = math.hypot(Pe[0][0] - Pe[-1][0], Pe[0][1] - Pe[-1][1]) < 1e-6
        Pi, Ji = ([] if ferme else [(0., Pe[0][1]), (0., Pe[-1][1])]), []
    else:
        Pi, Ji = profil(wi, 'int')
        if len(Pi) < 2:
            return {'err': 'Paroi intérieure : ajoute au moins une forme, '
                    'ou coche « aucune ».'}
    if min(p[0] for p in Pi + Pe) < -1e-6:
        return {'err': 'Un profil passe de l\'autre côté de l\'axe '
                '(rayon négatif) : vérifie les formes.', 'warn': warn}
    Pi = [(max(r, 0.), z) for r, z in Pi]
    Pe = [(max(r, 0.), z) for r, z in Pe]
    cotes = []                                # (r1, z1, r2, z2, nature)

    def chaine(L, nat):
        for a, b in zip(L, L[1:]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-9:
                cotes.append((a[0], a[1], b[0], b[1], nat))
    if Pi:
        chaine(Pi, 'axe' if sans else 'int')
        chaine([Pi[-1], Pe[-1]], 'haut')
    chaine(Pe[::-1], 'ext')
    if Pi:
        chaine([Pe[0], Pi[0]], 'bas')
    n = len(cotes)
    if n > 3000:
        return {'err': 'Profil trop détaillé.'}
    for i in range(n):                        # contour qui se recoupe ?
        a, b = cotes[i][:2], cotes[i][2:4]
        for j in range(i + 2, n - (1 if i == 0 else 0)):
            p, q = cotes[j][:2], cotes[j][2:4]
            if max(a[0], b[0]) < min(p[0], q[0]) or \
                    max(p[0], q[0]) < min(a[0], b[0]) or \
                    max(a[1], b[1]) < min(p[1], q[1]) or \
                    max(p[1], q[1]) < min(a[1], b[1]):
                continue
            if coupe_seg(a, b, p, q):
                return {'err': 'Les parois se croisent : vérifie les deux '
                        'profils (départs, longueurs, sens).', 'warn': warn}
    surf = sum(r1 * z2 - r2 * z1 for r1, z1, r2, z2, _ in cotes) / 2
    vol = 2 * math.pi * abs(sum((z2 - z1) * (r1 * r1 + r1 * r2 + r2 * r2)
                                for r1, z1, r2, z2, _ in cotes) / 6)
    if abs(surf) < 1e-9:
        return {'err': 'Volume vide : vérifie les profils.', 'warn': warn}
    R = [v for q in cotes for v in (q[0], q[2])]
    Z = [v for q in cotes for v in (q[1], q[3])]
    rmin, rmax, zmin, zmax = min(R), max(R), min(Z), max(Z)
    S = max(g, max(rmax - rmin, zmax - zmin) / 60)

    def bords(*nats):
        return Bords([q[:4] for q in cotes if q[4] in nats], S)
    tous = bords('int', 'haut', 'ext', 'bas', 'axe')
    murs = bords('int', 'haut', 'ext', 'bas')

    def geo(r, z):                            # centre possible (sans entree)
        return r >= -1e-12 and tous.dedans(r, z) and \
            not murs.proche(r, z, c - 1e-9)
    # grille de la coupe : centres possibles, zones reliees entre elles
    hs = g / 6
    nr, nz = int((rmax - rmin) / hs) + 2, int((zmax - zmin) / hs) + 2
    if nr * nz > 90000:
        hs *= math.sqrt(nr * nz / 90000.)
        nr, nz = int((rmax - rmin) / hs) + 2, int((zmax - zmin) / hs) + 2
    r0, z0 = rmin, zmin
    ok = set()
    for i in range(nr + 1):
        veille(P)
        for j in range(nz + 1):
            if geo(r0 + i * hs, z0 + j * hs):
                ok.add((i, j))
    if not ok:
        return {'err': 'Les billes ne rentrent pas : espace trop petit '
                'pour ce diamètre (et ces jeux).', 'warn': warn}
    zones, zone = [], {}
    for n0 in ok:                             # zones reliees (8 voisins)
        if n0 in zone:
            continue
        zone[n0], pile, L = len(zones), [n0], []
        while pile:
            p = pile.pop()
            L.append(p)
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    q = (p[0] + a, p[1] + b)
                    if q in ok and q not in zone:
                        zone[q] = len(zones)
                        pile.append(q)
        zones.append(L)
    entree = P.get('entree') or 'tout'
    if entree == 'tout':
        acces = ok
        exclus = []
    else:
        nat = {'int': ('int', 'axe'), 'haut': ('haut',), 'bas': ('bas',),
               'ext': ('ext',)}.get(entree, ('int', 'axe'))
        porte = bords(*nat)
        if not porte.c:
            return {'err': {'haut': 'Pas d\'ouverture en haut : les deux '
                            'parois s\'y rejoignent.',
                            'bas': 'Pas d\'ouverture en bas : les deux '
                            'parois s\'y rejoignent.'}.get(
                entree, 'Entrée introuvable.'), 'warn': warn}
        bon = set()
        for k, L in enumerate(zones):
            for (i, j) in L:
                if porte.proche(r0 + i * hs, z0 + j * hs, c + 1.5 * hs):
                    bon.add(k)
                    break
        if not bon:
            return {'err': 'Entrée trop étroite : aucune bille ne peut '
                    'entrer par là.', 'warn': warn}
        acces = set(p for k in bon for p in zones[k])
        exclus = [p for k, L in enumerate(zones) if k not in bon for p in L]

    def pos(r, z):                            # centre possible et accessible
        if not geo(r, z):
            return False
        if acces is ok:
            return True
        i, j = int(math.floor((r - r0) / hs)), int(math.floor((z - z0) / hs))
        return (i, j) in acces or (i + 1, j) in acces or \
            (i, j + 1) in acces or (i + 1, j + 1) in acces
    J = [list(p) for p in Ji + Je]
    J += [[q[0], q[1]] for q in (Pi[:1] + Pi[-1:] + Pe[:1] + Pe[-1:])]
    return dict(pos=pos, c=c, cotes=cotes, bords=bords, sans=sans, hs=hs,
                grille=(r0, z0, nr, nz), acces=acces, vol=vol, d=d,
                warn=warn, zmin=zmin, zmax=zmax, rmin=rmin, rmax=rmax,
                piece=[rmin, rmin, rmax, rmax, zmin, zmax - zmin],
                contour=[[round(q[0], 4), round(q[1], 4), q[4]]
                         for q in cotes],
                cercles=[[round(a, 4), round(b, 4)] for a, b in J],
                exclus=[[round(r0 + i * hs, 3), round(z0 + j * hs, 3)]
                        for i, j in exclus[:6000]], nexclus=len(exclus))


def isolignes(F, nr, nz, r0, z0, hs, e):
    """Lignes de niveau F = e (carres marchants) : [[(r, z), ...]]."""
    pts, adj = {}, {}

    def pt(k):
        if k not in pts:
            t, i, j = k
            a = F[i][j]
            b = F[i + 1][j] if t == 'h' else F[i][j + 1]
            f = (e - a) / (b - a)
            pts[k] = (r0 + (i + f) * hs, z0 + j * hs) if t == 'h' else \
                (r0 + i * hs, z0 + (j + f) * hs)
        return k

    def lie(a, b):
        adj.setdefault(pt(a), []).append(pt(b))
        adj.setdefault(b, []).append(a)
    for i in range(nr):
        Fi, Fj = F[i], F[i + 1]
        for j in range(nz):
            s = (Fi[j] >= e, Fj[j] >= e, Fj[j + 1] >= e, Fi[j + 1] >= e)
            if s[0] == s[1] == s[2] == s[3]:
                continue
            ar = {0: ('h', i, j), 1: ('v', i + 1, j), 2: ('h', i, j + 1),
                  3: ('v', i, j)}               # bas, droite, haut, gauche
            coins = ((0, 3), (0, 1), (1, 2), (2, 3))   # aretes de chaque coin
            seuls = [q for q in range(4) if s[q] != s[(q + 1) % 4] and
                     s[q] != s[(q + 3) % 4]]
            if len(seuls) == 4:                 # col : selon le centre
                m = (Fi[j] + Fj[j] + Fj[j + 1] + Fi[j + 1]) / 4 >= e
                for q in range(4):
                    if s[q] != m:
                        lie(ar[coins[q][0]], ar[coins[q][1]])
            else:
                x = [ar[q] for q in range(4) if s[q] != s[(q + 1) % 4]]
                lie(x[0], x[1])
    lignes, vus = [], set()
    for depart in sorted(adj, key=lambda k: len(adj[k]) != 1):
        if depart in vus:
            continue
        L, k, av = [], depart, None
        while k is not None and k not in vus:
            vus.add(k)
            L.append(pts[k])
            suiv = [q for q in adj[k] if q != av and q not in vus]
            av, k = k, (suiv[0] if suiv else None)
        if len(L) > 1:
            lignes.append(L)
    return lignes


def coques_libres(W, g, base, P, passe):
    """Couches qui suivent les parois 'base' (lignes de niveau de la
    distance a ces parois) ; sur chaque couche, anneaux de billes poses
    l'un apres l'autre le long de la ligne. Renvoie [(r, z, m, ph, k)]."""
    pos, c, hs = W['pos'], W['c'], W['hs']
    r0, z0, nr, nz = W['grille']
    B, T = W['bords'](*base), W['bords']('int', 'haut', 'ext', 'bas', 'axe')
    if not B.c:
        return []
    F = []
    for i in range(nr + 1):
        veille(P)
        F.append([B.dist(r0 + i * hs, z0 + j * hs)
                  if T.dedans(r0 + i * hs, z0 + j * hs) else -1.
                  for j in range(nz + 1)])
    Fmax = max(max(x) for x in F)
    h = g / 12
    grille, tout = {}, []

    def libre(T_, gr):
        X, Z = int(math.floor(T_[0] / g)), int(math.floor(T_[1] / g))
        for G in (grille, gr):
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for U in G.get((X + i, Z + j), ()):
                        if ecart(T_, U) < g - 1e-9:
                            return False
        return True

    def anneau(r, z, av, gr):
        if not pos(r, z):
            return None
        M = 1 if r < E else m_max(r, g)
        for m in ([M] if M <= 3 else [M, M - 1]):
            phs = []
            if av:
                phs = [av[3] + math.pi / (m * av[2] // math.gcd(m, av[2])),
                       av[3]]
            for ph in phs + [2 * math.pi / m * q / 8 for q in range(8)]:
                if libre((r, z, m, ph), gr):
                    return (r, z, m, ph)
        return None

    def coque(e, k):
        gr, out = {}, []
        for L in isolignes(F, nr, nz, r0, z0, hs, e):
            veille(P)
            S = [0.]
            for a, b in zip(L, L[1:]):
                S.append(S[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))

            def en(s, _i=[0]):
                i = min(max(_i[0], 0), len(S) - 2)
                while i > 0 and S[i] > s:
                    i -= 1
                while i < len(S) - 2 and S[i + 1] < s:
                    i += 1
                _i[0] = i
                f = 0. if S[i + 1] <= S[i] else (s - S[i]) / (S[i + 1] - S[i])
                return (L[i][0] + f * (L[i + 1][0] - L[i][0]),
                        L[i][1] + f * (L[i + 1][1] - L[i][1]))
            s, av, tot = 0., None, S[-1]
            while s <= tot + E:
                t = anneau(*(en(min(s, tot)) + (av, gr)))
                if t is None:
                    s += h
                    continue
                lo = max(s - h, av[4] if av else 0.)   # affinage
                if s > lo:
                    for _ in range(8):
                        mi = (lo + s) / 2
                        rr, zz = en(mi)
                        if pos(rr, zz) and (rr < E or t[2] <=
                                            m_max(rr, g)) and \
                                libre((rr, zz, t[2], t[3]), gr):
                            s, t = mi, (rr, zz, t[2], t[3])
                        else:
                            lo = mi
                U = t + (k,)
                out.append(U)
                gr.setdefault((int(math.floor(U[0] / g)),
                               int(math.floor(U[1] / g))), []).append(U)
                av = t + (s,)
                s += h / 3
        return out
    e, k = c * (1 + 1e-7) + 1e-9, 0
    while e <= Fmax + E:
        if k == 0:
            cands = [(e, coque(e, 0))]
        else:
            cands = [(e + g * f, coque(e + g * f, k))
                     for f in (0.8, 0.866, 0.93, 1.0)]
        sc = [(sum(x[2] for x in o) / ((ee - e) if k else 1), ee, o)
              for ee, o in cands]
        best = max(sc, key=lambda x: x[0])
        if best[2]:
            for U in best[2]:
                grille.setdefault((int(math.floor(U[0] / g)),
                                   int(math.floor(U[1] / g))), []).append(U)
            tout += best[2]
            PROGRES.update(billes=sum(x[2] for x in tout), couche=k + 1,
                           passe=passe)
            e = best[1]
        else:
            e += g * 0.866
        k += 1
    return tout


def reseau_libre(W, g, P, passe):
    """Empilement compact (CFC) limite a la zone accessible : pour chaque
    plan, intervalles de rayon permis (balayage + dichotomie), puis 6
    decalages / rotations du plan ; on garde le meilleur."""
    pos, hs = W['pos'], W['hs']
    rmin, rmax = max(W['rmin'] - hs, 0.), W['rmax'] + hs
    pas = hs / 2

    def permis(z):
        out, r, av, deb = [], rmin, False, None
        while r <= rmax + pas:
            p = pos(r, z)
            if p != av:
                a, b = r - pas, r
                if r > rmin:
                    for _ in range(14):
                        m = (a + b) / 2
                        if pos(m, z) == p:
                            b = m
                        else:
                            a = m
                if p:
                    deb = b if r > rmin else rmin
                else:
                    out.append((deb, a))
                av = p
            r += pas
        if av:
            out.append((deb, rmax))
        return out
    zs = sorted(set(W['zmin'] + j * hs for j in range(int((W['zmax'] -
                                                            W['zmin']) / hs)
                                                        + 2)))
    zb = None                                 # 1er plan : au plus bas
    for z in zs:
        veille(P)
        if permis(z):
            zb = z
            break
    if zb is None:
        return []
    a = zb - hs
    for _ in range(14):
        m = (a + zb) / 2
        if permis(m):
            zb = m
        else:
            a = m
    dz, plans, z, k = g * math.sqrt(2. / 3), [], zb, 0
    while z <= W['zmax'] + E:
        veille(P)
        plans.append((z, k, permis(z)))
        z, k = z + dz, k + 1
    n = int(rmax / g) + 3
    best = []
    for ox, oy, rot in ((0, 0, 0), (.33, 0, .3), (0, .25, .7),
                        (.5, .2, 1.1), (.15, .4, .15), (.4, .4, .5)):
        co, si, out = math.cos(rot), math.sin(rot), []
        for z, k, I in plans:
            veille(P)
            if not I:
                continue
            sx, sy = ((0, 0), (g / 2, g / (2 * math.sqrt(3))),
                      (g, g / math.sqrt(3)))[k % 3]
            for j in range(-2 * n, 2 * n + 1):
                v = j * g * math.sqrt(3) / 2 + sy + oy * g
                for i in range(-2 * n, 2 * n + 1):
                    u = (i + j / 2.) * g + sx + ox * g
                    x, y = u * co - v * si, u * si + v * co
                    r = math.hypot(x, y)
                    for a, b in I:
                        if a <= r <= b:
                            out.append((x, y, z, k))
                            break
        if len(out) > len(best):
            best = out
        PROGRES.update(billes=len(best), passe=passe)
    return [p for p in best if pos(math.hypot(p[0], p[1]), p[2])]


def essais_libres(W, g, P):
    """Rangements essayes pour une forme libre."""
    bases = [('couches depuis les parois', ('int', 'haut', 'ext', 'bas'))]
    bases.append(('couches depuis l\'extérieur', ('ext',)))
    if not W['sans']:
        bases.append(('couches depuis l\'intérieur', ('int',)))
    nb = len(bases) + 1
    PROGRES.update(passes=nb)
    essais = []
    for q, (nom, base) in enumerate(bases, 1):
        essais.append((nom, [
            (r * math.cos(ph + 2 * math.pi * j / m),
             r * math.sin(ph + 2 * math.pi * j / m), z, k)
            for r, z, m, ph, k in coques_libres(W, g, base, P, q)
            for j in range(m)]))
    essais.append(('empilement compact', reseau_libre(W, g, P, nb)))
    return essais


# ==== SECTION 4/5 : SERVEUR LOCAL (pilotage depuis la page) ==========
DERNIER = {'res': None, 'nom': 'billes'}
DERNIER3D = {'res': None, 'P': {}}        # dernier calcul de la page Beta 3D
VERROU = threading.Lock()


def lire_texte(chemin):
    """Lit un fichier texte quel que soit l'encodage choisi a
    l'enregistrement (UTF-8, UTF-8 avec BOM, UTF-16 du Bloc-notes, ANSI)."""
    with open(chemin, 'rb') as fi:
        brut = fi.read()
    if brut[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return brut.decode('utf-16')
    try:
        return brut.decode('utf-8-sig')
    except UnicodeDecodeError:
        return brut.decode('cp1252', 'replace')


class Serveur(ThreadingMixIn, HTTPServer):
    """Une requete = un fil : une connexion ouverte d'avance par le
    navigateur (Chrome, Edge) ne peut plus bloquer tout le programme."""
    daemon_threads = True
    allow_reuse_address = (os.name != 'nt')  # evite les collisions sous Windows

    def handle_error(self, request, adresse):
        x = sys.exc_info()[1]
        if not isinstance(x, (ConnectionError, OSError)):
            print('[billes] erreur : %s: %s' % (type(x).__name__, x))


class Page(BaseHTTPRequestHandler):
    timeout = 20                             # connexion muette : coupee

    def log_message(self, fmt, *a):
        print('[billes] ' + (fmt % a))

    def envoi(self, txt, typ='application/json', nom=None):
        data = txt.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', typ + '; charset=utf-8')
        if nom:
            self.send_header('Content-Disposition',
                             'attachment; filename="%s"' % nom)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionError, OSError):   # page fermee ou rechargee
            pass

    def do_GET(self):                        # page ou telechargement
        chemin = self.path.split('?', 1)[0]
        if chemin == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
            return
        if chemin == '/ping':                # diagnostic
            return self.envoi(json.dumps({'ok': True, 'version': VERSION,
                                          'python': sys.version.split()[0]}))
        if chemin == '/guide':               # mini manuel pour l'IA
            try:                             # fichier perso s'il existe
                txt = lire_texte(GUIDE)
            except OSError:
                txt = MANUEL
            return self.envoi(txt, 'text/markdown')
        if chemin == '/3d':                  # page Beta 3D
            return self.envoi(PAGE3D.replace('__VERSION__', VERSION),
                              'text/html')
        if chemin == '/progres3d':
            return self.envoi(json.dumps(PROGRES))
        if chemin == '/profil':              # profil de la page principale
            P = DERNIER.get('P') or {}
            return self.envoi(json.dumps(
                {k: P.get(k) for k in ('segs', 'r0', 'z0')} if P.get('segs')
                else {'err': 'Calcule d\'abord un profil sur la page '
                      'principale (même onglet du navigateur ou non).'}))
        if chemin == '/dl/pts3d':
            P = DERNIER3D['P']
            return self.envoi(pts_3d(DERNIER3D['res'], P) if DERNIER3D['res']
                              else '', 'text/plain', re.sub(
                                  r'[^\w-]', '_', P.get('nom') or 'billes_3d')
                              + '.pts')
        if chemin == '/dl/pts':
            return self.envoi(fichier_pts(DERNIER['res']) if DERNIER['res']
                              else '', 'text/plain', DERNIER['nom'] + '.pts')
        self.envoi(PAGE, 'text/html')        # page incluse (section 5)

    def do_POST(self):                       # /calc /export /stop
        try:                                 # toujours une reponse JSON
            self.traiter()
        except Exception as x:
            print('[billes] erreur sur %s : %s: %s' % (self.path,
                                                        type(x).__name__, x))
            self.envoi(json.dumps({'billes': [], 'err': [
                'Erreur du programme Python : %s: %s' % (type(x).__name__,
                                                         x)]}))

    def traiter(self):
        chemin = self.path.split('?', 1)[0]
        n = int(self.headers.get('Content-Length') or 0)
        brut = self.rfile.read(n).decode('utf-8', 'replace') if n else ''
        P = json.loads(brut or '{}')
        if chemin in ('/contact', '/creo'):
            self.envoi(json.dumps((contact if chemin == '/contact'
                                   else creo)(P)))
            return
        if chemin == '/stop':
            self.envoi('{}')
            threading.Thread(target=self.server.shutdown).start()
            return
        if chemin in ('/calc3d', '/export3d'):
            return self.page3d(chemin, P)
        with VERROU:
            ETAT['n'] += 1                   # les calculs plus anciens
            P['_n'] = ETAT['n']              # s'arretent d'eux-memes
        try:
            res = calcul(P)
        except Abandon:
            return self.envoi('{"abandon": true}')
        except Trop:
            res = {'billes': [], 'err': ['Plus de %d billes : augmente le '
                   'diam\u00e8tre ou r\u00e9duis la pi\u00e8ce.' % MAXB]}
        except Exception as x:
            print('[billes] erreur de calcul : %s: %s' % (type(x).__name__, x))
            res = {'billes': [], 'err': ['erreur de calcul : %s' % x]}
        nom = re.sub(r'[^\w-]', '_', P.get('nom') or 'billes')
        DERNIER.update(res=res, nom=nom, P=P)
        if chemin == '/export' and res.get('billes'):
            contenu = fichier_pts(res)
            if contenu:
                os.makedirs(DOSSIER, exist_ok=True)
                res['fichier'] = os.path.join(DOSSIER, nom + '.pts')
                with open(res['fichier'], 'w', encoding='utf-8') as fo:
                    fo.write(contenu)
        self.envoi(json.dumps(res))


def page3d(self, chemin, P):
    """Page Beta 3D : calcul (long, avec avancement) ou export du dernier
    calcul (sans le refaire)."""
    if chemin == '/export3d':
        res = DERNIER3D['res']
        if not res:
            return self.envoi(json.dumps({'err': 'Calcule d\'abord.'}))
        DERNIER3D['P'] = P
        os.makedirs(DOSSIER, exist_ok=True)
        f = os.path.join(DOSSIER, re.sub(r'[^\w-]', '_', P.get('nom') or
                                         'billes_3d') + '.pts')
        with open(f, 'w', encoding='utf-8') as fo:
            fo.write(pts_3d(res, P))
        return self.envoi(json.dumps({'fichier': f, 'n': res['n']}))
    with VERROU:
        ETAT['n3d'] += 1
        P['_n'], P['_k'] = ETAT['n3d'], 'n3d'
    try:
        res = entre_parois(P)
    except Abandon:
        return self.envoi('{"abandon": true}')
    except Trop:
        res = {'err': 'Plus de %d billes : augmente le diam\u00e8tre ou '
               'r\u00e9duis le volume.' % MAXB}
    if 'points' in res:
        DERNIER3D.update(res=res, P=P)
    self.envoi(json.dumps(res))


Page.page3d = page3d


def arrete_ancien(port):
    """Si un ancien billes.py occupe deja le port, on lui demande de
    s'arreter, pour que la page ne parle jamais a une vieille version."""
    with socket.socket() as so:
        so.settimeout(0.5)
        if so.connect_ex(('127.0.0.1', port)) != 0:
            return                           # port libre
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            'http://127.0.0.1:%d/stop' % port, data=b'{}', method='POST')
        opener.open(req, timeout=3).read()
        print('Ancienne instance de billes.py arretee (port %d).' % port)
    except Exception:
        print('Le port %d est occupe par un programme qui ne repond pas ;'
              ' on prend le suivant.' % port)
        return
    time.sleep(0.8)


def main():
    if sys.version_info < (3, 6):
        raise SystemExit('Il faut Python 3.6 ou plus recent (ici %s).'
                         % sys.version.split()[0])
    arrete_ancien(8765)
    srv = None
    for port in range(8765, 8800):           # 1er port libre
        try:
            srv = Serveur(('127.0.0.1', port), Page)
            break
        except OSError:
            pass
    if srv is None:
        raise SystemExit('Erreur : aucun port libre entre 8765 et 8799.')
    url = 'http://127.0.0.1:%d' % port
    print('billes.py %s - Python %s - dossier %s'
          % (VERSION, sys.version.split()[0], ICI))
    print('Interface : %s' % url)
    print('La page s\'ouvre toute seule ; sinon, copier cette adresse dans '
          'le navigateur.')
    print('Laisser cette fenetre ouverte. Arret : bouton "Quitter" de la '
          'page ou Ctrl+C.')

    def ouvre():
        try:
            webbrowser.open(url)
        except Exception:
            pass
    threading.Timer(0.5, ouvre).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    srv.server_close()
    print('Programme arrete.')


def lancer():
    """Lance main() ; en cas de probleme la fenetre reste ouverte pour
    lire le message (utile quand on lance par double-clic)."""
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BaseException as x:
        if isinstance(x, SystemExit) and not isinstance(x.code, str):
            raise
        if isinstance(x, SystemExit):
            print(x.code)
        else:
            import traceback
            traceback.print_exc()
        try:
            input('\nProbleme au lancement (message ci-dessus). '
                  'Entree pour fermer...')
        except Exception:
            pass
        sys.exit(1)


# ==== SECTION 5/5 : PAGES WEB ET MINI MANUEL (inclus) ================
# Le texte ci-dessous est le mini manuel envoye a l'assistant IA, puis la
# page principale (PAGE) et la page Beta 3D (PAGE3D). Modifiable avec un editeur de
# texte (garder les ''' qui l'entourent).

MANUEL = r'''# Mini manuel de billes.py (pour l'assistant IA)

Tu aides un utilisateur de billes.py, un outil qui place des billes sur une
pièce de révolution et exporte leurs centres pour Creo (.pts). Tu reçois
ci-dessous l'état de la pièce (bilan, rangées, réglages en JSON) puis la
demande. Réponds en français, brièvement, puis donne UNIQUEMENT les blocs
utiles parmi les deux suivants. L'utilisateur colle ta réponse dans l'outil,
qui applique ces blocs et ignore le reste du texte.

## Bloc ```regles : ajoute des règles de suppression

Une ligne = une règle. Une bille est enlevée si elle remplit TOUTES les
conditions d'une ligne ; les lignes s'additionnent. `#` = commentaire.

| Code     | Sens                                                        |
|----------|-------------------------------------------------------------|
| R2,5-7   | rangées 2 et 5 à 7 (numérotées de bas en haut)              |
| C1-4     | billes 1 à 4 dans la rangée                                 |
| A30-90   | angle de 30 à 90° (A350-10 passe par 0°)                    |
| Z10-20   | hauteur du centre de 10 à 20 mm                             |
| F2       | forme n°2 du profil (F1 = tout en bas)                      |
| K3       | une rangée sur 3 (3, 6, 9…) ; K3+1 → rangées 1, 4, 7…       |
| J2       | une bille sur 2 dans chaque rangée (même syntaxe que K)     |

Exemple :
```regles
F1 K2        # une rangée sur deux sur la forme 1
Z40-999      # rien au-dessus de 40 mm
```
Préfère Z et F à R : les numéros de rangée changent si le profil change.

## Bloc ```json : change des réglages

Objet JSON avec seulement les clés à changer :

- `d` diamètre des billes (mm) ; `p` enfoncement en rainure (mm)
- `side` : "ext" (extérieur) ou "int" (alésage)
- `mode` : "man" (manuel) ou "opt" (optimisé, maximum de billes)
- `jeu` jeu mini entre billes, `marge` marge aux extrémités (mode opt, mm)
- `pt` pas visé entre billes d'une rangée (mode man, mm) ; `q` true/false
  rangées en quinconce (mode man)
- `a0` angle de départ (°), `span` secteur couvert (°, 360 = tour complet)
- `axe` : "Z", "X" ou "Y" (axe de révolution dans Creo) ; `nom` du fichier
- `unite` : "mm" ou "in" (unité du modèle Creo, export converti)
- `r0`, `z0` : rayon et hauteur du départ du profil (bas de la pièce)
- `segs` : liste COMPLÈTE des formes du profil, de bas en haut. Chaque
  forme : `t` ("cyl", "arc", "plat", "cone"), `L` (longueur ; rayon pour un
  arc), `a` (angle : cône = angle / axe, arc = angle balayé, + bombé vers
  l'axe, − creux), options `cut` ("", "z" ou "r") et `cv` (valeur d'arrêt),
  `inc` (inclinaison de départ d'un arc, vide = tangent), et en mode manuel
  `nr` (rangées, vide = auto), `ps` (espacement mm), `s0` (début mm),
  `n` (billes par rangée, vide = auto).
  Cylindre : L > 0 monte, L < 0 descend. Zone plate : L > 0 vers
  l'extérieur, L < 0 vers l'axe.
- `nerv` : liste COMPLÈTE des nervures : `t` épaisseur au début (côté
  bas du profil, mm), `t2` épaisseur à la fin (vide = `t`), `n` nombre sur
  le tour, `a` angle de la 1re, `j` jeu (mm), `z1` `z2` hauteurs et `r1`
  `r2` rayons couverts (vide = sans limite).
- `regles` (texte, remplace toutes les règles) ou `regles_ajout` (texte
  ajouté aux règles existantes) ; `man` liste des clics "rangée:bille".

Exemple :
```json
{"mode": "opt", "jeu": 0.2,
 "segs": [{"t": "cyl", "L": 40}, {"t": "arc", "L": 10, "a": 90},
          {"t": "plat", "L": -30}]}
```

Ne mets jamais de commentaires dans le JSON. Si la demande est ambiguë,
pose une question au lieu de donner des blocs.
'''

PAGE = r'''<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Billes sur pièce de révolution</title>
<style>
:root{
  --acier:#E2E6EA; --plan:#F7F8F9; --blanc:#FFFFFF; --encre:#1C2632;
  --gris:#5D6A77; --trait:#C7CED6; --prusse:#1F4E79; --laiton:#A87A24;
  --rouge:#B5302A;
  --f:"Bahnschrift","DIN Alternate","DIN 2014","Roboto Condensed",
      "Arial Narrow",Arial,sans-serif;
  --m:"Cascadia Mono",Consolas,"SF Mono",Menlo,monospace;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;font:14px/1.4 var(--f);color:var(--encre);
  background:var(--acier);display:grid;
  grid-template-columns:370px minmax(0,1fr);
  font-variant-numeric:tabular-nums}
button,input,select,textarea{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--prusse);outline-offset:1px}

/* ---------- colonne de réglages ---------- */
aside{background:var(--plan);border-right:1px solid var(--trait);
  display:flex;flex-direction:column;height:100vh;min-height:0}
.entete{padding:15px 18px 0}
h1{font-size:20px;font-weight:600;font-stretch:condensed;margin:0;
  line-height:1.15}
.sous{color:var(--gris);margin:2px 0 12px;font-size:13px}
.onglets{display:flex;border-bottom:1px solid var(--trait);padding:0 10px}
.onglets button{flex:1;border:0;background:none;cursor:pointer;
  padding:8px 2px 7px;font-size:14px;color:var(--gris);
  border-bottom:3px solid transparent;margin-bottom:-1px;white-space:nowrap}
.onglets button:hover{color:var(--encre)}
.onglets button[aria-selected=true]{color:var(--encre);font-weight:600;
  border-bottom-color:var(--prusse)}
.onglets .nb[hidden]{display:none}
.onglets .nb{display:inline-block;min-width:17px;padding:0 5px;
  margin-left:4px;border-radius:9px;background:var(--acier);
  font-size:11px;font-weight:600;color:var(--gris);line-height:17px}
.volet{flex:1;overflow:auto;padding:14px 18px 30px;min-height:0}
.volet[hidden]{display:none}
h3{font-size:13.5px;font-weight:600;margin:20px 0 6px;color:var(--encre)}
h3:first-child{margin-top:2px}
.aide{color:var(--gris);font-size:12.5px;margin:8px 0 0}
details.aide summary{cursor:pointer;color:var(--prusse);list-style:none}
details.aide summary::-webkit-details-marker{display:none}
details.aide[open] summary{margin-bottom:6px}
.err{color:var(--rouge);font-size:12.5px;margin:4px 0 0;
  white-space:pre-line}
.err:empty{display:none}

/* bouton « i » et bulle d'explication */
.info{display:inline-grid;place-items:center;width:17px;height:17px;
  padding:0;margin-left:6px;border-radius:50%;border:1px solid var(--trait);
  background:var(--blanc);color:var(--prusse);cursor:pointer;flex:none;
  font:italic 700 11.5px/1 Georgia,"Times New Roman",serif;
  vertical-align:1px}
.info:hover,.info[aria-expanded=true]{background:var(--prusse);
  border-color:var(--prusse);color:#fff}
#pop{position:fixed;z-index:20;display:none;width:340px;max-width:calc(100vw
  - 16px);background:var(--blanc);border:1px solid var(--trait);
  border-left:3px solid var(--prusse);border-radius:3px;padding:10px 13px 11px;
  box-shadow:0 8px 28px rgba(28,38,50,.18);font-size:13px;line-height:1.45}
#pop h4{margin:0 0 6px;font-size:14px}
#pop p{margin:0 0 7px}#pop p:last-child{margin:0}
.lib{display:inline-flex;align-items:center}
.lib label{cursor:pointer}
.col{display:flex;flex-direction:column;gap:5px;padding:4px 0 8px;
  font-size:13.5px}
textarea.texte{font:13.5px/1.45 var(--f);min-height:70px}
.boutons{display:flex;gap:8px;margin-top:8px}
.volet a{color:var(--prusse)}

/* une ligne de réglage : libellé à gauche, valeur à droite */
.ligne{display:flex;align-items:center;justify-content:space-between;
  gap:12px;min-height:36px;padding:3px 0;font-size:13.5px}
.ligne+.ligne{border-top:1px solid #E6E9EC}
.ligne>.in{width:118px;flex:none}
.ligne>.seg{flex:none;min-width:150px}
.in{display:flex;align-items:center;background:var(--blanc);
  border:1px solid var(--trait);border-radius:3px;min-width:0}
.in:focus-within{border-color:var(--prusse);
  box-shadow:0 0 0 2px rgba(31,78,121,.15)}
.in input,.in select{flex:1;min-width:0;width:100%;border:0;
  background:none;font-size:14px;color:var(--encre);padding:5px 7px;
  outline:none;text-align:right}
.in select{text-align:left}
.in input::placeholder{color:#9AA5B1}
.in i{font-style:normal;color:var(--gris);padding-right:7px;
  font-size:12px;white-space:nowrap}
input.faux{color:var(--rouge);font-weight:600}

/* contrôle segmenté */
.seg{display:flex;border:1px solid var(--trait);border-radius:3px;
  overflow:hidden;background:var(--blanc)}
.seg label{flex:1;position:relative;cursor:pointer}
.seg input{position:absolute;opacity:0;inset:0;cursor:pointer}
.seg span{display:block;text-align:center;padding:5px 9px;
  font-size:13px;color:var(--gris);white-space:nowrap}
.seg label+label span{border-left:1px solid var(--trait)}
.seg input:checked+span{background:var(--prusse);color:#fff}
.seg input:focus-visible+span{outline:2px solid var(--laiton);
  outline-offset:-3px}
.seg.large{width:100%;margin-bottom:4px}

/* interrupteur */
.inter{appearance:none;-webkit-appearance:none;width:34px;height:19px;
  border-radius:10px;background:var(--trait);position:relative;
  cursor:pointer;transition:background .15s;margin:0;flex:none}
.inter::after{content:"";position:absolute;top:2px;left:2px;width:15px;
  height:15px;border-radius:50%;background:#fff;transition:transform .15s}
.inter:checked{background:var(--prusse)}
.inter:checked::after{transform:translateX(15px)}

/* mode optimisé : les réglages manuels s'effacent */
.seulopt{display:none}
.opt .seulopt{display:flex}
.opt p.seulopt{display:block}
.opt .sansopt{display:none}
.opt .forme .man{opacity:.35;pointer-events:none}

/* empilement des formes : le haut de la liste = le haut de la pièce */
.pile{border:1px solid var(--trait);border-radius:4px;background:var(--blanc);
  overflow:hidden}
.forme{border-left:4px solid var(--z);padding:8px 9px 8px 9px}
.forme+.forme{border-top:1px solid var(--trait)}
.l1{display:flex;align-items:center;gap:7px}
.num{font-weight:600;color:var(--z);min-width:22px;font-size:14px}
.l1 select{flex:1;min-width:0;border:1px solid transparent;
  border-radius:3px;background:none;font-size:14px;font-weight:600;
  padding:2px 2px;cursor:pointer}
.l1 select:hover,.l1 select:focus{border-color:var(--trait)}
.outils{display:flex;flex:none}
.outils button{border:0;background:none;color:var(--gris);cursor:pointer;
  width:24px;height:24px;border-radius:3px;font-size:14px;line-height:1}
.outils button:hover{background:var(--acier);color:var(--encre)}
.outils button:disabled{opacity:.25;cursor:default;background:none}
.l2{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;
  margin:6px 0 0 29px}
.mini{display:flex;align-items:center;gap:5px;font-size:12.5px;
  color:var(--gris)}
.mini .in{width:86px}
.mini .in input{padding:3px 6px;font-size:13.5px}
.mini .in select{padding:3px 4px;font-size:13px}
.plus{margin-left:auto;border:0;background:none;cursor:pointer;
  color:var(--prusse);font-size:12.5px;padding:2px 0;white-space:nowrap}
.plus b{font-weight:600}
.det{display:grid;grid-template-columns:1fr 1fr;gap:7px 12px;
  margin:8px 0 2px 29px;padding-top:8px;border-top:1px dashed var(--trait)}
.det .mini{flex-direction:column;align-items:stretch;gap:2px;min-width:0}
.det .mini .in{width:auto}
.base{display:flex;align-items:center;flex-wrap:wrap;gap:6px 12px;
  padding:8px 9px 9px 13px;background:#EEF1F4;
  border-top:2px solid var(--encre)}
.base .titre{font-size:12.5px;font-weight:600;width:100%}
.ajout{width:100%;border:1px dashed var(--gris);background:none;
  border-radius:3px;padding:6px;cursor:pointer;color:var(--gris);
  margin-bottom:6px;font-size:13.5px}
.ajout:hover{border-color:var(--prusse);color:var(--prusse)}
.vide-liste{padding:12px;color:var(--gris);font-size:13px;text-align:center}
details.repli{margin-top:20px}
details.repli summary{cursor:pointer;font-size:13.5px;font-weight:600;
  color:var(--prusse);margin-bottom:6px}
.creo{border:1px solid var(--trait);border-radius:4px;background:var(--blanc);
  padding:8px 9px 9px;margin-bottom:6px}
.creo .det{margin:6px 0 0;padding-top:0;border-top:0}
.creo .seg span{padding:5px 4px}
#cr-apercu{color:var(--encre)}
.creo .err:empty,.creo .aide:empty{display:none}

/* règles */
textarea{width:100%;min-height:80px;resize:vertical;
  font:13px/1.5 var(--m);border:1px solid var(--trait);border-radius:3px;
  padding:6px 8px;background:var(--blanc)}
textarea:focus{border-color:var(--prusse);outline:none;
  box-shadow:0 0 0 2px rgba(31,78,121,.15)}
dl.syntaxe{display:grid;grid-template-columns:auto 1fr;gap:4px 10px;
  margin:10px 0 0;font-size:12.5px;align-items:baseline}
dl.syntaxe dt button{font:12.5px var(--m);border:1px solid var(--trait);
  background:var(--blanc);border-radius:3px;padding:1px 6px;
  cursor:pointer;color:var(--prusse)}
dl.syntaxe dt button:hover{border-color:var(--prusse)}
dl.syntaxe dd{margin:0;color:var(--gris)}

/* calculateur de contact */
table.res{width:100%;border-collapse:collapse;margin-top:10px;
  font-size:13px}
table.res td{padding:5px 0;border-top:1px solid var(--trait);
  vertical-align:baseline}
table.res td:last-child{text-align:right;font-weight:600;
  white-space:nowrap;padding-left:10px}
table.res tr.alerte td{color:var(--rouge);font-weight:600}
.lien{border:0;background:none;color:var(--prusse);cursor:pointer;
  padding:0;font-size:12.5px;text-decoration:underline}

/* ---------- zone de travail ---------- */
main{display:grid;height:100vh;min-height:0;padding:10px;gap:10px;
  grid-template-columns:minmax(0,1fr) minmax(0,1fr);
  grid-template-rows:auto minmax(0,1.15fr) minmax(0,1fr)}
.barre{grid-column:1/3;display:flex;flex-wrap:wrap;align-items:center;
  gap:6px 20px;background:var(--plan);border:1px solid var(--trait);
  border-radius:3px;padding:9px 14px}
.mesure b{display:block;font-size:21px;font-weight:600;line-height:1.1}
.mesure span{font-size:12.5px;color:var(--gris)}
.mesure.alerte b{color:var(--rouge)}
.actions{margin-left:auto;display:flex;gap:6px;align-items:center}
.btn{border:1px solid var(--trait);background:var(--blanc);
  padding:7px 12px;border-radius:3px;cursor:pointer;font-size:13.5px;
  text-decoration:none;color:var(--encre);white-space:nowrap}
.btn:hover{border-color:var(--gris)}
.btn:disabled{opacity:.45;cursor:default}
.btn.prim{background:var(--prusse);border-color:var(--prusse);color:#fff;
  font-weight:600}
.btn.prim:hover{background:#173d60}
.btn.discret{border-color:transparent;background:none;color:var(--gris)}
#occupe{display:none;color:var(--gris);font-size:13px}
.calcul #occupe{display:inline}
.corps{transition:opacity .2s .35s}
.calcul .corps{opacity:.55}
#msg{flex-basis:100%;margin:0;color:var(--laiton);font-size:12.5px;
  white-space:pre-line}
#msg:empty{display:none}
.panneau{background:var(--plan);border:1px solid var(--trait);
  border-radius:3px;display:flex;flex-direction:column;min-height:0}
.panneau header{display:flex;justify-content:space-between;gap:12px;
  align-items:baseline;padding:7px 11px;border-bottom:1px solid var(--trait)}
.panneau h2{font-size:15px;margin:0;font-weight:600}
.panneau header small{color:var(--gris);font-size:12.5px;text-align:right}
.corps{position:relative;flex:1;min-height:0}
.corps canvas{position:absolute;inset:0;width:100%;height:100%;
  display:block}
#v3{cursor:grab}#v3:active{cursor:grabbing}
#dev{cursor:crosshair}
#p-dev{grid-column:1/3}
.leg{display:inline-flex;align-items:center;gap:5px;margin-left:12px}
.leg svg{flex:none}
#bulle{position:fixed;pointer-events:none;background:var(--encre);
  color:#fff;font-size:12.5px;padding:5px 8px;border-radius:3px;
  display:none;z-index:9;white-space:nowrap}
#erreur-js{position:fixed;left:0;right:0;top:0;z-index:30;padding:9px 14px;
  background:var(--rouge);color:#fff;font-size:13.5px;font-weight:600}
#toast{position:fixed;right:16px;bottom:16px;max-width:520px;
  background:var(--encre);color:#fff;padding:10px 14px;border-radius:3px;
  font-size:13.5px;opacity:0;transform:translateY(8px);
  transition:opacity .2s,transform .2s;pointer-events:none;z-index:9}
#toast.on{opacity:1;transform:none}
.fin{display:grid;place-items:center;height:100vh;text-align:center;
  grid-column:1/-1}
.fin h2{font-size:22px;margin:0 0 6px}
.fin p{color:var(--gris);margin:0}

@media (max-width:980px){
  body{grid-template-columns:1fr}
  aside{border-right:0;border-bottom:1px solid var(--trait);height:auto}
  .volet{overflow:visible}
  main{height:auto;grid-template-columns:1fr;
    grid-template-rows:auto 340px 340px 300px}
  .barre,#p-dev{grid-column:1}
}
@media (prefers-reduced-motion:reduce){
  *{transition:none!important}
}
</style>
</head>
<body>
<!-- ===== ADRESSE DE L'ASSISTANT IA INTERNE (Open WebUI) =====
     Écrire l'adresse entre les deux balises ci-dessous, sans guillemets.
     Exemple :  <div id="lien-assistant" hidden>http://ia-interne:3000</div> -->
<div id="lien-assistant" hidden></div>

<aside>
  <div class="entete">
    <h1>Billes sur pièce de révolution</h1>
    <p class="sous">Centres de billes pour Creo (.pts) · <a href="/3d"
      target="_blank" rel="noopener" title="Remplir de billes, en plusieurs
      couches, le volume entre deux parois (cylindres ou cônes)">Bêta 3D :
      entre deux parois ↗</a></p>
  </div>
  <div class="onglets" role="tablist" aria-label="Réglages">
    <button type="button" role="tab" id="o-piece" aria-controls="v-piece"
      aria-selected="true">Pièce</button>
    <button type="button" role="tab" id="o-billes" aria-controls="v-billes"
      aria-selected="false">Billes</button>
    <button type="button" role="tab" id="o-retraits"
      aria-controls="v-retraits" aria-selected="false">Retraits<span
      class="nb" id="nb-retraits" hidden></span></button>
    <button type="button" role="tab" id="o-export" aria-controls="v-export"
      aria-selected="false">Export</button>
    <button type="button" role="tab" id="o-ia" aria-controls="v-ia"
      aria-selected="false">IA</button>
  </div>

  <!-- ===== Pièce : le profil se lit de bas en haut, comme la pièce ===== -->
  <section class="volet" id="v-piece" role="tabpanel" aria-labelledby="o-piece">
    <h3>Où vont les billes ?<button type="button" class="info" data-info="side">i</button></h3>
    <div class="seg large" role="radiogroup" aria-label="Côté des billes">
      <label><input type="radio" name="side" value="ext" checked>
        <span>Sur l'extérieur</span></label>
      <label><input type="radio" name="side" value="int">
        <span>Dans un alésage</span></label>
    </div>

    <h3>Ajout rapide depuis Creo<button type="button" class="info" data-info="creo">i</button></h3>
    <div id="creo" class="creo">
      <div class="seg large" role="radiogroup" aria-label="Type de surface">
        <label><input type="radio" name="cr-t" value="cyl" checked><span>Cylindre</span></label>
        <label><input type="radio" name="cr-t" value="cone"><span>Cône</span></label>
        <label><input type="radio" name="cr-t" value="plan"><span>Plan</span></label>
        <label><input type="radio" name="cr-t" value="sph"><span>Sphère</span></label>
      </div>
      <div class="det" id="cr-champs"></div>
      <p class="aide" id="cr-depuis"></p>
      <p class="aide" id="cr-apercu"></p>
      <p class="err" id="cr-err"></p>
      <div class="boutons"><button type="button" class="btn prim"
        id="cr-ajout">Ajouter en haut (Entrée)</button></div>
    </div>

    <h3>Profil de la pièce<button type="button" class="info" data-info="profil">i</button></h3>
    <button type="button" class="ajout" id="ajout">Ajouter une forme en haut
      de la pièce</button>
    <div class="pile">
      <div id="formes"></div>
      <div class="base">
        <span class="titre">Départ du profil (bas de la pièce)<button type="button" class="info" data-info="depart">i</button></span>
        <label class="mini">Rayon<span class="in"><input type="text" inputmode="decimal" autocomplete="off"
          step="any" name="r0" value="50"><i>mm</i></span></label>
        <label class="mini">Hauteur<span class="in"><input type="text" inputmode="decimal" autocomplete="off"
          step="any" name="z0" value="0"><i>mm</i></span></label>
      </div>
    </div>
    <details class="aide">
      <summary>Comment décrire le profil</summary>
      Le profil part du point de départ et monte, forme après forme.
      Cylindre : longueur positive pour monter, négative pour descendre.
      Zone plate : positive vers l'extérieur, négative vers l'axe. Cône :
      angle par rapport à l'axe. Arc : rayon, puis angle positif pour un
      arrondi bombé, négatif pour un congé creux. « Options » permet de
      couper une forme à une hauteur ou à un rayon, de faire partir un arc
      avec une inclinaison donnée et de régler les rangées en mode manuel.
    </details>
  </section>

  <!-- ===== Billes : la bille, le placement, le secteur ===== -->
  <section class="volet" id="v-billes" role="tabpanel" aria-labelledby="o-billes"
    hidden>
    <h3>La bille</h3>
    <div class="ligne"><span class="lib"><label for="p-d">Diamètre (Ø) de la bille</label><button type="button" class="info" data-info="d">i</button></span><span class="in"><input id="p-d" type="text" inputmode="decimal" autocomplete="off"
      step="any" name="d" value="6"><i>mm</i></span></div>
    <div class="ligne"><span class="lib"><label for="p-rb">soit un rayon de</label><button type="button" class="info" data-info="rb">i</button></span><span class="in"><input id="p-rb"
      type="text" inputmode="decimal" autocomplete="off" value="3"><i>mm</i></span></div>
    <div class="ligne"><span class="lib"><label for="p-p">Enfoncement en rainure</label><button type="button" class="info" data-info="p">i</button></span><span class="in"><input id="p-p"
      type="text" inputmode="decimal" autocomplete="off" step="any" name="p" value="0"><i>mm</i></span></div>
    <h3>Placement<button type="button" class="info" data-info="mode">i</button></h3>
    <div class="seg large" role="radiogroup" aria-label="Mode de placement">
      <label><input type="radio" name="mode" value="man" checked>
        <span>Manuel, forme par forme</span></label>
      <label><input type="radio" name="mode" value="opt">
        <span>Optimisé (maximum)</span></label>
    </div>
    <div class="ligne seulopt"><span class="lib"><label for="p-jeu">Jeu mini entre billes</label><button type="button" class="info" data-info="jeu">i</button></span><span class="in"><input id="p-jeu"
      type="text" inputmode="decimal" autocomplete="off" step="any" min="0" name="jeu" value="0.2"><i>mm</i>
      </span></div>
    <div class="ligne seulopt"><span class="lib"><label for="p-marge">Marge aux extrémités</label><button type="button" class="info" data-info="marge">i</button></span><span class="in"><input id="p-marge"
      type="text" inputmode="decimal" autocomplete="off" step="any" min="0" name="marge" value="0"><i>mm</i>
      </span></div>
    <div class="ligne sansopt"><span class="lib"><label for="p-pt">Pas entre billes (auto)</label><button type="button" class="info" data-info="pt">i</button></span><span class="in"><input id="p-pt"
      type="text" inputmode="decimal" autocomplete="off" step="any" name="pt" value="8"><i>mm</i></span></div>
    <div class="ligne sansopt"><span class="lib"><label for="p-q">Rangées en quinconce</label><button type="button" class="info" data-info="q">i</button></span><input id="p-q" type="checkbox"
      class="inter" name="q"></div>
    <h3>Sur le tour<button type="button" class="info" data-info="tour">i</button></h3>
    <div class="ligne"><span class="lib"><label for="p-a0">Angle de départ</label><button type="button" class="info" data-info="a0">i</button></span><span class="in"><input id="p-a0" type="text" inputmode="decimal" autocomplete="off"
      step="any" name="a0" value="0"><i>°</i></span></div>
    <div class="ligne"><span class="lib"><label for="p-span">Secteur couvert</label><button type="button" class="info" data-info="span">i</button></span><span class="in"><input id="p-span" type="text" inputmode="decimal" autocomplete="off"
      step="any" name="span" value="360"><i>°</i></span></div>
    <p class="aide seulopt">L'optimiseur couvre tout le profil d'un seul
      tenant et choisit lui-même les rangées, sans chevauchement ni bille
      dans la matière. Les retraits s'appliquent ensuite.</p>


    <details class="repli sansopt" id="aide-man">
      <summary>Aide au réglage (mode manuel)<button type="button" class="info" data-info="calc">i</button></summary>
      <p class="aide">Calculée avec le diamètre de la bille ci-dessus, sur
        le rayon des centres d'une rangée. Sert à choisir l'espacement des
        rangées et le nombre de billes par rangée des formes.</p>
      <div id="calc">
        <div class="ligne"><span class="lib"><label for="c-R">Rayon des centres</label><button type="button" class="info" data-info="c_R">i</button></span><span class="in"><input
          type="text" inputmode="decimal" autocomplete="off" id="c-R"><i>mm</i></span></div>
        <div class="ligne"><span class="lib"><label for="c-j">Jeu visé entre billes</label></span><span class="in"><input
          type="text" inputmode="decimal" autocomplete="off" id="c-j" value="0"><i>mm</i></span></div>
        <div class="ligne"><span class="lib"><label for="c-N">Billes par rangée</label><button type="button" class="info" data-info="c_N">i</button></span><span class="in"><input
          type="text" inputmode="decimal" autocomplete="off" id="c-N" placeholder="maxi"></span></div>
      </div>
      <p class="err" id="c-err"></p>
      <table class="res" id="c-res"></table>
    </details>
  </section>

  <!-- ===== Export : fichier .pts pour Creo ===== -->
  <section class="volet" id="v-export" role="tabpanel" aria-labelledby="o-export"
    hidden>
    <h3>Fichier pour Creo<button type="button" class="info" data-info="exportc">i</button></h3>
    <div class="ligne"><span class="lib">Axe de la pièce<button type="button" class="info" data-info="axe">i</button></span>
      <div class="seg" role="radiogroup" aria-label="Axe de la pièce">
        <label><input type="radio" name="axe" value="Z" checked>
          <span>Z</span></label>
        <label><input type="radio" name="axe" value="X"><span>X</span></label>
        <label><input type="radio" name="axe" value="Y"><span>Y</span></label>
      </div>
    </div>
    <div class="ligne"><span class="lib">Unité du modèle Creo<button type="button" class="info" data-info="unite">i</button></span>
      <div class="seg" role="radiogroup" aria-label="Unité du modèle Creo">
        <label><input type="radio" name="unite" value="mm" checked>
          <span>mm</span></label>
        <label><input type="radio" name="unite" value="in">
          <span>pouce</span></label>
      </div>
    </div>
    <div class="ligne"><span class="lib"><label for="p-nom">Nom du fichier</label><button type="button" class="info" data-info="nom">i</button></span><span class="in"><input id="p-nom" name="nom"
      value="billes"><i>.pts</i></span></div>
    <p class="aide">Dans Creo : Point, Offset Coordinate System, choisir le
      repère, puis Import du fichier .pts.</p>
    <h3>Vérifier dans Creo<button type="button" class="info" data-info="verif">i</button></h3>
    <p class="aide">Les deux chiffres à comparer sont affichés en haut de
      la page après chaque calcul : le rayon des centres (distance entre
      l'axe et un point importé) et la distance mini entre deux centres
      (elle doit dépasser le diamètre de ta sphère Creo).</p>
  </section>

  <!-- ===== Retraits : nervures et règles ===== -->
  <section class="volet" id="v-retraits" role="tabpanel"
    aria-labelledby="o-retraits" hidden>
    <h3>Nervures<button type="button" class="info" data-info="nerv">i</button></h3>
    <button type="button" class="ajout" id="ajout-nerv">Ajouter une
      nervure</button>
    <div class="pile" id="nervs"></div>
    <p class="aide">Bandes verticales réparties sur le tour. Hauteur vide =
      toute la pièce. Toute bille qui touche une nervure, jeu compris, est
      enlevée.</p>

    <h3>Règles de suppression<button type="button" class="info" data-info="regles">i</button></h3>
    <textarea id="regles" spellcheck="false"
      placeholder="Exemple : F1 K2 A0-90"></textarea>
    <p class="err" id="regerr"></p>
    <p class="aide">Une ligne par règle : une bille est enlevée si elle
      remplit toutes les conditions de la ligne. Cliquer sur un code
      l'insère.</p>
    <dl class="syntaxe" id="syntaxe"></dl>
  </section>

  <!-- ===== IA : assistant interne ===== -->
  <section class="volet" id="v-ia" role="tabpanel" aria-labelledby="o-ia"
    hidden>
    <h3>Assistant IA interne<button type="button" class="info"
      data-info="ia">i</button></h3>
    <div class="col"><span class="lib"><label for="ia-url">Adresse du site</label><button
      type="button" class="info" data-info="ia_url">i</button></span>
      <span class="in"><input type="url" id="ia-url" style="text-align:left"
      placeholder="http://ia.entreprise.local" autocomplete="url"></span>
      </div>
    <div class="ligne"><span class="lib"><label for="ia-modele">Modèle (facultatif)</label><button
      type="button" class="info" data-info="ia_modele">i</button></span>
      <span class="in" style="width:150px"><input id="ia-modele"
      style="text-align:left" placeholder="par défaut"></span></div>
    <label class="ligne">Joindre le mini manuel<input type="checkbox"
      class="inter" id="ia-manuel" checked></label>
    <label class="ligne">Discussion temporaire<input type="checkbox"
      class="inter" id="ia-temp"></label>

    <h3>Ta demande</h3>
    <textarea id="ia-dem" class="texte" placeholder="Exemple : enlève une rangée sur deux sur le cylindre, sauf la première"></textarea>
    <div class="boutons">
      <button type="button" class="btn prim" id="ia-envoyer">Envoyer à
        l'assistant</button>
      <button type="button" class="btn" id="ia-copier">Copier
        seulement</button>
    </div>
    <div class="boutons">
      <button type="button" class="btn" id="ia-dl-msg">Télécharger le
        message</button>
      <button type="button" class="btn" id="ia-dl-man">Télécharger le mini
        manuel</button>
    </div>
    <p class="aide" id="ia-msg" role="status"></p>
    <p class="aide">L'assistant reçoit le mini manuel de l'outil, le bilan,
      la liste des rangées et tous les réglages actuels, puis ta demande.
      <a href="/guide" target="_blank" rel="noopener">Lire le mini
      manuel</a></p>

    <h3>Réponse de l'assistant<button type="button" class="info"
      data-info="ia_rep">i</button></h3>
    <textarea id="ia-rep" class="texte" placeholder="Colle ici la réponse complète de l'assistant"></textarea>
    <div class="boutons">
      <button type="button" class="btn prim" id="ia-appliquer">Appliquer la
        réponse</button>
    </div>
    <p class="aide" id="ia-retour" role="status"></p>
  </section>
</aside>

<main>
  <div class="barre">
    <div class="mesure"><b id="m-gard">–</b><span>billes gardées</span></div>
    <div class="mesure"><b id="m-enl">–</b><span>enlevées</span></div>
    <div class="mesure"><b id="m-rang">–</b><span>rangées</span></div>
    <div class="mesure" id="b-chev"><b id="m-chev">–</b>
      <span>chevauchements<button type="button" class="info" data-info="m_chev">i</button></span></div>
    <div class="mesure"><b id="m-jeu">–</b><span>jeu mini entre billes<button type="button" class="info" data-info="m_jeu">i</button></span>
    </div>
    <span id="occupe" role="status">Calcul en cours…</span>
    <div class="actions">
      <button type="button" class="btn" id="annul" disabled>
        Annuler les clics</button>
      <a class="btn" href="/dl/pts" id="dl">Télécharger le .pts</a>
      <button type="button" class="btn prim" id="export">
        Exporter le .pts</button>
      <button type="button" class="btn discret" id="quit">Quitter</button>
    </div>
    <p id="msg"></p>
  </div>

  <section class="panneau">
    <header><h2>Coupe<button type="button" class="info" data-info="v_coupe">i</button></h2><small>une bille par rangée</small></header>
    <div class="corps"><canvas id="cp"></canvas></div>
  </section>

  <section class="panneau">
    <header><h2>Vue 3D<button type="button" class="info" data-info="v_3d">i</button></h2>
      <small>glisser pour tourner, molette pour zoomer, clic sur une bille
        pour l'enlever ou la remettre, double-clic pour recentrer</small></header>
    <div class="corps"><canvas id="v3"></canvas></div>
  </section>

  <section class="panneau" id="p-dev">
    <header><h2>Développé<button type="button" class="info" data-info="v_dev">i</button></h2>
      <small>clic sur une bille pour l'enlever ou la remettre
        <span class="leg"><svg width="12" height="12"><circle cx="6" cy="6"
          r="5" fill="#1F4E79"/></svg>gardée</span>
        <span class="leg"><svg width="12" height="12"><circle cx="6" cy="6"
          r="4.5" fill="none" stroke="#9AA5B1" stroke-width="1.5"/></svg>
          enlevée par règle</span>
        <span class="leg"><svg width="12" height="12"><circle cx="6" cy="6"
          r="4.5" fill="none" stroke="#B5302A" stroke-width="1.5"/></svg>
          enlevée au clic</span>
        <span class="leg"><svg width="12" height="12"><circle cx="6" cy="6"
          r="4.5" fill="#1F4E79" stroke="#B5302A" stroke-width="2"/></svg>
          remise au clic</span>
        <span class="leg"><svg width="12" height="12"><circle cx="6" cy="6"
          r="4.5" fill="none" stroke="#8A5A12" stroke-width="1.5"/></svg>
          sous nervure</span></small></header>
    <div class="corps"><canvas id="dev"></canvas></div>
  </section>
</main>

<div id="bulle"></div>
<div id="pop" role="dialog" aria-live="polite"></div>
<div id="toast" role="status"></div>

<script>
/* Script de secours, séparé du reste : les onglets marchent et les erreurs
   s'affichent même si le script principal ne peut pas démarrer. */
(function () {
  function bandeau(t, permanent) {
    var d = document.getElementById('erreur-js');
    if (d && d.getAttribute('data-permanent') && !permanent) return;
    if (!d) {
      d = document.createElement('div'); d.id = 'erreur-js';
      d.setAttribute('role', 'alert');
      document.body.insertBefore(d, document.body.firstChild);
    }
    if (permanent) d.setAttribute('data-permanent', '1');
    d.textContent = t;
  }
  window.bandeauErreur = bandeau;
  window.effaceErreur = function () {
    var d = document.getElementById('erreur-js');
    if (d && !d.getAttribute('data-permanent')) d.remove();
  };
  if (location.protocol === 'file:') {
    bandeau('Cette page a été ouverte en double-cliquant sur le fichier : '
      + 'elle ne peut pas parler au programme Python. Lance « python '
      + 'billes.py » puis utilise l\'adresse qu\'il affiche, en général '
      + 'http://127.0.0.1:8765');
  }
  window.addEventListener('error', function (e) {
    bandeau('Erreur dans l\'interface, ligne ' + (e.lineno || '?') + ' : '
      + (e.message || 'inconnue') + '. Si tu viens de modifier le fichier, '
      + 'vérifie cette ligne (guillemets droits " ou \' uniquement).');
  });
  var onglets = document.querySelectorAll('.onglets [role=tab]');
  Array.prototype.forEach.call(onglets, function (b) {
    b.addEventListener('click', function () {
      Array.prototype.forEach.call(onglets, function (o) {
        var on = o === b;
        o.setAttribute('aria-selected', on ? 'true' : 'false');
        document.getElementById(o.getAttribute('aria-controls')).hidden = !on;
      });
    });
  });
})();
</script>
<script>
'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s).replace(/[&"<>]/g, c =>
  ({'&': '&amp;', '"': '&quot;', '<': '&lt;', '>': '&gt;'}[c]));

/* ---------- données ---------- */
const TYPES = {          // libellé, nom du 1er champ, pictogramme
  cyl:  ['Cylindre',     'Longueur', 'M10 2v16M5 2v16'],
  arc:  ['Arc de rayon', 'Rayon',    'M4 18A14 14 0 0 1 18 4'],
  plat: ['Zone plate',   'Longueur', 'M2 10h16M2 15h16'],
  cone: ['Cône',         'Longueur', 'M5 18 15 2']
};
const ZONES = [[208,59,30],[39,64,40],[163,42,30],[282,26,40],
               [16,50,42],[197,24,38]];
const zc = (k, dl = 0, a = 1) => {
  const idx = (Math.max(1, Math.floor(+k) || 1) - 1) % ZONES.length;
  const [h, s, l] = ZONES[idx];
  return `hsla(${h},${s}%,${Math.max(8, Math.min(88, l + dl))}%,${a})`;
};
const REGLES = [
  ['R2,5-7', 'rangées'],
  ['C1-4',   'billes dans la rangée'],
  ['A0-90',  'secteur en degrés (A350-10 passe par 0°)'],
  ['Z10-20', 'hauteur du centre, en mm'],
  ['F2',     'forme du profil'],
  ['K3',     'une rangée sur 3 (K3+1 : rangées 1, 4, 7…)'],
  ['J2',     'une bille sur 2 dans chaque rangée']
];
const ENCRE = '#1C2632', GRIS = '#5D6A77', LAITON = '#A87A24',
      NERV = '#8A5A12',
      ROUGE = '#B5302A', ENLEVE = '#9AA5B1';
const mx = T => T.reduce((p, v) => v > p ? v : p, -Infinity);
const mn = T => T.reduce((p, v) => v < p ? v : p, Infinity);
const nf = v => v == null || v === '' || !Number.isFinite(Number(v)) ? '–' :
  Number(v).toLocaleString('fr-FR', {maximumFractionDigits: 2});

let SG = [
  {t: 'cyl',  L: 40,  a: 0,  nr: '', ps: 8, s0: 0, n: ''},
  {t: 'arc',  L: 10,  a: 90, nr: '', ps: 8, s0: 0, n: ''},
  {t: 'plat', L: -30, a: 0,  nr: '', ps: 8, s0: 0, n: ''}
].map(g => ({inc: '', cut: '', cv: '', ...g}));
let NV = [];                           // nervures
let man = new Set(), B = [], Q = {}, LIGNES = [], tm, seq = 0, uid = 0;
let HIT_CP = [], HIT_DEV = [], HIT_3D = [], bouge = 0, vue = {yaw: .6, pit: -.45, zoom: 1}, drag;

/* ---------- explications « i » ---------- */
const INFOS = {
  creo: ['Ajout rapide depuis Creo', `Pour construire le profil en
recopiant les mesures de Creo (Analyse > Mesure, sur chaque surface), de bas
en haut. Choisir le type de surface, taper les valeurs, Entrée : la forme
s'ajoute en haut du profil et les champs se vident pour la surface
suivante.\n\nCylindre : diamètre + longueur ou aire.\nCône (y compris un
« presque cylindre » en dépouille) : les deux diamètres, dans n'importe quel
ordre, + hauteur ou aire.\nPlan (fond, épaulement, couronne) : diamètre
intérieur et extérieur, 0 pour un disque plein.\nSphère : rayon sphérique,
aire et centre X Y Z.\n\nL'outil part de la fin actuelle du profil et
prévient si la surface n'y commence pas (surface oubliée entre les deux).`],
  profil: ['Profil de la pièce', `La pièce est une pièce de révolution :
on décrit sa demi-coupe, du bas vers le haut, comme une suite de formes.
La liste se lit comme la pièce : la forme du haut est en haut, F1 est tout
en bas, et le point de départ est sous F1.\n\nChaque forme part de la fin de
la précédente. Les billes sont posées sur ce profil, côté extérieur ou côté
alésage. La couleur de chaque forme se retrouve dans les trois vues.`],
  depart: ['Départ du profil', `Point où commence la forme F1 : son rayon
(distance à l'axe) et sa hauteur. Le profil monte à partir de ce point.\n\n
Exemple : un cylindre de Ø100 qui commence à z = 0 → rayon 50, hauteur 0.
Attention : Creo donne souvent un DIAMÈTRE. Taper « 100/2 » : le calcul
est fait tout seul (marche dans tous les champs : 35/2, (80-6)/2, 17,5).`],
  f_L: ['Longueur ou rayon', `Cylindre : longueur le long de l'axe ; positive
pour monter, négative pour descendre.\n\nZone plate : longueur radiale ;
positive vers l'extérieur, négative vers l'axe.\n\nCône : longueur le long
de la génératrice.\n\nArc : c'est le rayon de courbure.\n\nSi un arrêt à une
hauteur ou à un rayon est réglé, cette valeur ne sert plus qu'à donner le
sens et la limite de recherche.`],
  f_a_arc: ['Angle de l’arc', `Angle balayé par l'arc, en degrés. Positif :
l'arc tourne vers l'axe (arrondi bombé, comme un congé sur une arête
extérieure). Négatif : l'arc tourne vers l'extérieur (congé creux, comme
au pied d'un épaulement).\n\nAvec un arrêt réglé, c'est l'angle maximal :
l'arc est coupé avant s'il atteint la hauteur ou le rayon demandé.`],
  f_a_cone: ['Angle du cône', `Inclinaison de la génératrice par rapport à
l'axe, en degrés. 0° = cylindre, 90° = zone plate. Positif : le cône
s'évase en montant ; négatif : il se resserre.`],
  f_cut: ['Arrêt de la forme', `Permet de couper une forme net, sans
connaître sa longueur exacte.\n\n« à une hauteur » : la forme s'arrête dès
qu'elle atteint la hauteur z donnée (utile pour une calotte coupée par un
plan).\n« à un rayon » : elle s'arrête au rayon r donné (par exemple une
zone plate jusqu'à r = 0, l'axe).\n\nSi la valeur n'est jamais atteinte, un
avertissement s'affiche en haut.`],
  f_cv: ['Valeur de coupe', `Hauteur z ou rayon r, en mm, où la forme est
coupée. Elle s'arrête au premier point où elle atteint cette valeur.`],
  f_inc: ['Inclinaison au départ', `Vide (« tangent ») : l'arc prolonge la
forme d'avant sans cassure.\n\nSinon, angle de la tangente au départ de
l'arc par rapport à l'axe (0° = vertical, vers le haut). Sert à faire
partir un arc d'une arête vive.`],
  f_nr: ['Rangées (mode manuel)', `Nombre de rangées posées sur cette forme.
« auto » : la forme est remplie de bout en bout avec l'espacement donné.\n\n
Ignoré en mode optimisé.`],
  f_ps: ['Espacement (mode manuel)', `Distance entre deux rangées, mesurée le
long du profil (sur un arc, le long de l'arc). Pour des rangées qui se
touchent, utiliser le pas donné par l'onglet Calcul.`],
  f_s0: ['Début (mode manuel)', `Position de la première rangée sur la
forme, mesurée depuis son début, le long du profil. 0 = rangée posée sur
la jonction avec la forme d'avant (elle n'est jamais posée deux fois).`],
  f_n: ['Billes par rangée (mode manuel)', `Nombre de billes sur chaque
rangée de cette forme. « auto » : calculé à partir du « Pas entre billes »
de l'onglet Billes, donc adapté au rayon de chaque rangée (utile sur un
arc ou une zone plate).`],
  rb: ['Rayon de la bille', `Même réglage que le diamètre, en rayon : les
deux champs sont liés. Taper ici le rayon de la sphère Creo (par exemple
2,5) remplit le diamètre (5).`],
  d: ['Diamètre des billes', `C'est le DIAMÈTRE : pour une sphère Creo de
rayon 2,5 mm, mettre 5 (ou taper 2,5 dans « soit un rayon de »). Sinon les
billes sont calculées deux fois trop petites et se chevauchent dans Creo.
\n\nDiamètre des billes en mm. Les points exportés
sont les centres des billes : la bille est tangente au profil, ou enfoncée
si un enfoncement est réglé.`],
  p: ['Enfoncement en rainure', `Profondeur dont chaque bille rentre dans la
pièce (rainure, logement), en mm. 0 = bille simplement posée et tangente.
Dans Creo, une sphère exactement tangente à la pièce peut refuser de se
créer : mettre alors un petit enfoncement, par exemple 0,01.
Le centre est alors à (diamètre/2 − enfoncement) du profil.`],
  side: ['Où vont les billes', `À choisir en premier. Extérieur : billes posées sur la surface
extérieure (arbre, bague).\nAlésage : billes posées à l'intérieur d'un
alésage ; le centre est décalé vers l'axe.`],
  mode: ['Mode de placement', `Manuel : tu règles les rangées forme par forme
(nombre, espacement, billes par rangée) dans les options de chaque forme.\n\n
Optimisé : l'outil couvre tout le profil d'un seul tenant et cherche le
maximum de billes. Il choisit la position de chaque rangée, son nombre de
billes et son décalage angulaire (quinconce optimale), sans chevauchement
et sans bille qui rentre dans la matière. Il compare plusieurs départs et
garde le meilleur.\n\nDans les deux modes, les nervures, règles et clics
s'appliquent après.`],
  jeu: ['Jeu mini entre billes', `Distance libre minimale imposée entre deux
billes en mode optimisé, en mm. 0 = billes jointives. Un petit jeu
(0,1 à 0,3 mm) laisse de la place aux tolérances de fabrication.`],
  marge: ['Marge aux extrémités', `Distance laissée libre au début et à la fin
du profil (mesurée le long de la ligne des centres), en mm. Évite qu'une
bille déborde du bord de la pièce.`],
  pt: ['Pas entre billes (auto)', `Utilisé quand « Billes par rangée » est sur
« auto » : distance visée entre deux billes voisines d'une rangée, en mm.
Le nombre de billes de chaque rangée est calculé à partir de ce pas et du
rayon de la rangée.`],
  q: ['Rangées en quinconce', `Décale une rangée sur deux d'un demi-pas
angulaire, pour que les billes se logent entre celles de la rangée
voisine. Permet de rapprocher les rangées. En mode optimisé, le décalage
est calculé au mieux automatiquement.`],
  a0: ['Angle de départ', `Angle, en degrés, de la première bille de chaque
rangée (0° = axe X du repère, sens trigonométrique). Sert aussi de début
au secteur couvert.`],
  span: ['Secteur couvert', `Portion du tour couverte par les billes, en
degrés, à partir de l'angle de départ. 360 = tour complet. Exemple : départ
30°, secteur 120° → billes de 30° à 150°.`],
  exportc: ['Export Creo', `Le fichier .pts contient une ligne « X Y Z » par
bille gardée (centres, en mm). Dans Creo : Point > Offset Coordinate
System > choisir le repère > Import du fichier. Creo accepte environ
30 000 points par import.`],
  axe: ['Axe de la pièce', `Axe du repère Creo qui correspond à l'axe de
révolution de la pièce. Les coordonnées sont permutées pour que la pièce
soit bien orientée à l'import.`],
  unite: ['Unité du modèle Creo', `Creo lit les nombres du fichier .pts dans
l'unité de la pièce. Si la pièce Creo est en pouces (gabarit « inlbs »),
des valeurs en mm donnent des billes 25,4 fois trop loin : choisir alors
« pouce », les coordonnées sont converties à l'export.\n\nPour vérifier :
dans Creo, mesurer la distance entre un point importé et l'axe. Elle doit
valoir le « rayon des centres » affiché en haut de la page (rayon de la
surface + rayon de la bille − enfoncement).`],
  nom: ['Nom du fichier', `Nom du fichier .pts écrit dans le dossier
export_billes, à côté de billes.py. Les caractères spéciaux sont remplacés
par « _ ».`],
  nerv: ['Nervures', `Une nervure est une bande verticale de matière (ou un
passage à laisser libre) sur la pièce. Toute bille qui la touche, jeu
compris, est enlevée. Le test est fait en 3D : distance du centre de la
bille à la nervure inférieure au rayon de la bille plus le jeu.\n\nLes
nervures sont dessinées en hachuré dans le développé et en marron dans la
vue 3D. Une bille sous une nervure ne peut pas être remise au clic.`],
  n_t: ['Épaisseur de la nervure', `Largeur de la nervure en mm, mesurée
perpendiculairement à son plan. Elle est réelle quel que soit le rayon :
sur un dessus plat, la bande paraît plus large en angle près de l'axe.\n\n
Début = bout de la nervure côté bas du profil (côté F1), fin = l'autre bout.
L'épaisseur varie régulièrement le long du profil entre les deux (nervure
en dépouille). « Épaisseur fin » vide = même épaisseur partout.`],
  n_r: ['Rayon de la nervure', `Zone en rayon couverte par la nervure, en mm
depuis l'axe. Sert surtout sur une zone plate (fond, dessus) : par exemple
« De rayon 30 » = la nervure s'arrête à 30 mm de l'axe et laisse libre le
disque central. Vide = depuis l'axe / jusqu'au bord.`],
  n_n: ['Nombre de nervures', `Nombre de nervures réparties régulièrement sur
le tour. 4 → une tous les 90°, 6 → une tous les 60°.`],
  n_a: ['Angle de départ', `Angle de la première nervure, en degrés. Les
autres suivent à intervalle régulier.`],
  n_j: ['Jeu autour de la nervure', `Marge supplémentaire en mm : une bille
est enlevée si elle passe à moins de ce jeu de la nervure.`],
  n_z: ['Hauteur de la nervure', `Zone en hauteur couverte par la nervure,
de z à z, en mm. Laisser vide pour aller jusqu'en bas ou jusqu'en haut.`],
  regles: ['Règles de suppression', `Une ligne = une règle. Une bille est
enlevée si elle remplit toutes les conditions de la ligne ; plusieurs
lignes s'additionnent.\n\nExemples : « R3-5 » enlève les rangées 3 à 5 ;
« K2 A0-90 » vide le quart 0-90° une rangée sur deux ; « F1 J3 » enlève
une bille sur trois sur la forme F1 ; « Z40-999 » enlève tout ce qui est
au-dessus de 40 mm.\n\nAttention : les numéros de rangée changent si le
profil ou le diamètre changent ; « Z » et « F » restent valables.`],
  calc: ['Aide au réglage', `Pour le mode manuel seulement (en mode
optimisé, l'outil trouve tout seul). Avec le diamètre de la bille réglé
plus haut et le rayon des centres d'une rangée : nombre maximal de billes
sur la rangée, pas angulaire, jeu obtenu, et espacement mini entre deux
rangées (alignées ou en quinconce) à reporter dans « Espacement » des
options de chaque forme.\n\nCe calcul ne change rien à la pièce.`],
  tour: ['Sur le tour', `Où commencent les billes sur le tour et quelle
portion du tour elles couvrent. 360° = tour complet.`],
  verif: ['Vérifier dans Creo', `Après l'import : mesurer la distance entre
un point et l'axe, elle doit valoir le rayon des centres affiché (environ
25 fois plus = mettre l'unité « pouce » ; 2 fois plus = un diamètre tapé à
la place d'un rayon). Si les sphères se chevauchent : la distance mini
entre centres affichée est plus petite que le diamètre de la sphère Creo
(vérifier le diamètre de la bille).`],
  c_R: ['Rayon des centres', `Vide = rayon des centres de la première
rangée de la pièce (affiché en gris). Distance entre l'axe et le centre
des billes, en mm. Pour des billes posées à l'extérieur d'un cylindre de rayon R :
R + diamètre/2 (moins l'enfoncement).`],
  c_N: ['Billes par rangée', `Facultatif. Laisser vide pour obtenir le
maximum. Avec une valeur, l'outil donne le rayon pour que ces billes
soient jointives et le jeu obtenu sur le rayon saisi (négatif = elles se
chevauchent).`],
  ia: ['Assistant IA interne', `Ouvre l'assistant de l'entreprise (Open
WebUI) avec ta demande, le mini manuel de l'outil et l'état actuel de la
pièce (bilan, liste des rangées, réglages).\n\nL'assistant répond avec des
blocs « regles » ou « json » : colle sa réponse complète dans « Réponse de
l'assistant » puis « Appliquer la réponse ».`],
  ia_url: ['Adresse du site', `Adresse de l'assistant interne, par exemple
http://ia.entreprise.local. Elle est mémorisée dans ce navigateur. On peut
aussi l'écrire une fois pour toutes dans billes.py (section 5, en haut
de la page), entre les
balises &lt;div id="lien-assistant" hidden&gt; et &lt;/div&gt;, sans
guillemets.`],
  ia_modele: ['Modèle', `Facultatif : identifiant du modèle Open WebUI à
utiliser (paramètre « model » de l'adresse). Si un modèle « assistant
billes » a été créé avec le mini manuel en prompt système, indique son
identifiant et décoche « Joindre le mini manuel ».`],
  ia_rep: ['Appliquer la réponse', `Colle la réponse complète de
l'assistant. L'outil y cherche les blocs \`\`\`regles (ajoutés aux règles
existantes) et \`\`\`json (réglages à changer : profil, nervures, diamètre,
mode…). Le reste du texte est ignoré. Le résumé de ce qui a été appliqué
s'affiche en dessous.`],
  v_coupe: ['Vue en coupe', `Demi-coupe de la pièce dans un plan passant par
l'axe : matière hachurée, axe en trait mixte, une bille dessinée par
rangée (de chaque côté). Les repères F1, F2… marquent le début de chaque
forme. Survoler une bille donne sa rangée, son rayon et sa hauteur.`],
  v_3d: ['Vue 3D', `Toutes les billes gardées, colorées par forme. Les billes
enlevées sont des petits points gris, les nervures des rubans marron.
Glisser pour tourner, molette pour zoomer, double-clic pour revenir à la
vue de départ.\n\nUn clic sur une bille l'enlève ou la remet, comme dans
le développé (les billes enlevées sont les petits points gris).`],
  v_dev: ['Développé', `La pièce déroulée à plat : l'angle en horizontal (0 à
360°), la position le long du profil en vertical (bas de la pièce en bas).
Chaque bille est dessinée à sa taille réelle sur sa rangée.\n\nUn clic
enlève ou remet une bille. Les nervures apparaissent en bandes
hachurées.`],
  m_chev: ['Chevauchements', `Nombre de paires de billes gardées qui se
recouvrent (centres à moins d'un diamètre). Doit être 0 pour une pièce
réalisable : augmenter l'espacement ou le jeu, ou passer en mode
optimisé.`],
  m_jeu: ['Jeu mini entre billes', `Plus petite distance libre entre deux
billes gardées, en mm. 0 = au moins deux billes se touchent ; négatif =
chevauchement.`]
};
function bi(k) {
  return `<button type="button" class="info" data-info="${k}"
    aria-expanded="false" aria-label="Explication : ${
    esc((INFOS[k] || ['?'])[0])}">i</button>`;
}
function ouvreInfo(b) {
  const p = $('#pop'), deja = b.getAttribute('aria-expanded') === 'true';
  fermeInfo();
  if (deja) return;
  const [t, x] = INFOS[b.dataset.info] || ['', ''];
  p.innerHTML = `<h4>${t}</h4>` + x.split(/\n\s*\n/).map(s =>
    `<p>${s.replace(/\n/g, ' ').trim()}</p>`).join('');
  p.style.display = 'block';
  const r = b.getBoundingClientRect(), w = p.offsetWidth, h = p.offsetHeight,
        cote = b.closest('aside');
  let l, y;
  if (cote && innerWidth > 980) {
    l = cote.getBoundingClientRect().right + 10; y = r.top - 10;
  } else {
    l = Math.min(r.left - 10, innerWidth - w - 8); y = r.bottom + 8;
    if (y + h > innerHeight - 8) y = r.top - h - 8;
  }
  p.style.left = Math.max(8, l) + 'px';
  p.style.top = Math.max(8, Math.min(y, innerHeight - h - 8)) + 'px';
  b.setAttribute('aria-expanded', 'true');
}
function fermeInfo() {
  $('#pop').style.display = 'none';
  for (const b of $$('.info[aria-expanded=true]'))
    b.setAttribute('aria-expanded', 'false');
}
document.addEventListener('click', e => {
  const b = e.target.closest('.info');
  if (b) { e.preventDefault(); e.stopPropagation(); return ouvreInfo(b); }
  if (!e.target.closest('#pop')) fermeInfo();
}, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape') fermeInfo(); });
$$('aside, main').forEach(el => el.addEventListener('scroll', fermeInfo,
  true));
for (const b of $$('.info')) {
  b.setAttribute('aria-expanded', 'false');
  b.setAttribute('aria-label', 'Explication : ' + (INFOS[b.dataset.info] || ['?'])[0]);
}

function badge() {
  const n = NV.length + $('#regles').value.split('\n')
    .filter(l => l.split('#')[0].trim()).length;
  $('#nb-retraits').hidden = !n; $('#nb-retraits').textContent = n;
}

/* ---------- formes du profil (le haut de la liste = le haut) ---------- */
const OUV = new WeakSet();
function mini(T, i, k, lib, unite, vide = '', cl = '', info = '') {
  const v = T[i][k] == null ? '' : T[i][k];
  const val = vide === 'auto' && (v === 0 || v === '0') ? '' : v;
  const id = 'm-' + (++uid);
  return `<div class="mini${cl}"><span class="lib"><label for="${id}">${
    esc(lib)}</label>${info ? bi(info) : ''}</span><span class="in"><input
    id="${id}" type="text" inputmode="decimal" autocomplete="off" step="any" data-k="${k}" value="${esc(val)
    }" placeholder="${esc(vide)}">${unite ? `<i>${unite}</i>` : ''}</span></div>`;
}
function options(g) {
  return [g.cut, String(g.inc == null ? '' : g.inc).trim() && g.t === 'arc',
    +g.nr > 0, +g.n > 0, +g.s0 !== 0].filter(Boolean).length;
}
function formes() {
  if (!SG.length) {
    $('#formes').innerHTML = '<p class="vide-liste">Aucune forme : '
      + 'ajoutez-en une.</p>';
    return;
  }
  $('#formes').innerHTML = SG.map((g, i) => {
    const T = TYPES[g.t] || TYPES.cyl, c = zc(i + 1), o = OUV.has(g),
          n = options(g), cut = g.cut || '', cid = 'c-' + (++uid);
    const angle = g.t === 'arc' ? mini(SG, i, 'a', g.cut ? 'Angle maxi'
      : 'Angle', '°', '', '', 'f_a_arc') : g.t === 'cone' ? mini(SG, i, 'a',
      'Angle', '°', '', '', 'f_a_cone') : '';
    const det = o ? `<div class="det">
      <div class="mini"><span class="lib"><label for="${cid}">Arrêt</label>${
        bi('f_cut')}</span><span class="in"><select id="${cid}" data-k="cut">${
        [['', g.t === 'arc' ? 'à l\'angle' : 'à la longueur'],
         ['z', 'à une hauteur'], ['r', 'à un rayon']].map(([v, t]) =>
        `<option value="${v}"${v === cut ? ' selected' : ''}>${t}</option>`)
        .join('')}</select></span></div>${cut ? mini(SG, i, 'cv',
        cut === 'z' ? 'Couper à z =' : 'Couper à r =', 'mm', '', '', 'f_cv')
        : '<span></span>'}${g.t === 'arc' ? mini(SG, i, 'inc',
        'Inclinaison au départ', '°', 'tangent', '', 'f_inc') + '<span></span>' : ''}${
      mini(SG, i, 'nr', 'Rangées', '', 'auto', ' man', 'f_nr')}${
      mini(SG, i, 'ps', 'Espacement', 'mm', '', ' man', 'f_ps')}${
      mini(SG, i, 's0', 'Début', 'mm', '', ' man', 'f_s0')}${
      mini(SG, i, 'n', 'Billes par rangée', '', 'auto', ' man', 'f_n')}</div>` : '';
    return `<div class="forme" style="--z:${c}" data-i="${i}">
      <div class="l1"><span class="num">F${i + 1}</span>
        <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
          <path d="${T[2]}" fill="none" stroke="${c}" stroke-width="2.2"
          stroke-linecap="round"/></svg>
        <select data-k="t" aria-label="Type de la forme F${i + 1}">${
          Object.keys(TYPES).map(t => `<option value="${t}"${t === g.t
          ? ' selected' : ''}>${TYPES[t][0]}</option>`).join('')}</select>
        <span class="outils"><button type="button" data-a="1"
          title="Monter dans la pièce" aria-label="Monter F${i + 1}"${
          i < SG.length - 1 ? '' : ' disabled'}>&#8593;</button><button
          type="button" data-a="-1" title="Descendre dans la pièce"
          aria-label="Descendre F${i + 1}"${i ? '' : ' disabled'}>&#8595;
          </button><button type="button" data-a="x" title="Supprimer"
          aria-label="Supprimer F${i + 1}">&times;</button></span></div>
      <div class="l2">${mini(SG, i, 'L', T[1], 'mm', '', '', 'f_L')}${angle}<button
        type="button" class="plus" data-a="o" aria-expanded="${o}">${o
        ? 'Masquer' : 'Options'}${!o && n ? ` <b>(${n})</b>` : ''}</button>
      </div>${det}</div>`;
  }).reverse().join('');
}
$('#formes').addEventListener('input', e => {
  const f = e.target.closest('.forme'), k = e.target.dataset.k;
  if (!f || !k) return;
  const g = SG[+f.dataset.i];
  if (!g) return;
  g[k] = e.target.matches(CHAMP) ? valeur(e.target.value) : e.target.value;
  if (k === 't') {
    if (g.t === 'arc' && !+g.a) g.a = 90;
    if (g.t === 'cone' && !+g.a) g.a = 30;
    formes();
    return calc();
  }
  if (k === 'cut') {
    formes();
    return calc();
  }
  planifie();
});
$('#formes').addEventListener('click', e => {
  const b = e.target.closest('button[data-a]');
  if (!b) return;
  const i = +b.closest('.forme').dataset.i, a = b.dataset.a;
  if (a === 'o') {
    OUV.has(SG[i]) ? OUV.delete(SG[i]) : OUV.add(SG[i]);
    return formes();
  }
  if (a === 'x') SG.splice(i, 1);
  else {
    const j = i + +a;
    if (j >= 0 && j < SG.length) [SG[i], SG[j]] = [SG[j], SG[i]];
  }
  formes(); calc();
});
$('#ajout').onclick = () => {
  const der = SG[SG.length - 1];
  SG.push(der ? {...der} : {t: 'cyl', L: 20, a: 0, nr: '', ps: 8, s0: 0,
    n: '', inc: '', cut: '', cv: ''});
  formes(); calc();
};

/* ---------- ajout rapide depuis Creo ---------- */
const CREO = {
  cyl:  [['D', 'Diamètre', 'mm'], ['L', 'Longueur', 'mm', 'ou aire'],
         ['A', 'ou Aire', 'mm²', 'ou longueur']],
  cone: [['D1', 'Diamètre 1', 'mm'], ['D2', 'Diamètre 2', 'mm'],
         ['H', 'Hauteur', 'mm', 'ou aire'], ['A', 'ou Aire', 'mm²',
         'ou hauteur']],
  plan: [['Di', 'Diamètre intérieur', 'mm', '0 = disque'],
         ['De', 'Diamètre extérieur', 'mm']],
  sph:  [['R', 'Rayon sphérique', 'mm'], ['A', 'Aire', 'mm²'],
         ['X', 'Centre X', 'mm'], ['Y', 'Centre Y', 'mm'],
         ['Z', 'Centre Z', 'mm']]
};
const crType = () => ($('[name=cr-t]:checked') || {}).value || 'cyl';
function crChamps() {
  const t = crType(), sens = t !== 'plan' ? `<div class="mini"><span
    class="lib">Sens</span><span class="in"><select data-c="sens"><option
    value="haut">vers le haut</option><option value="bas">vers le bas</option>
    </select></span></div>` : '';
  $('#cr-champs').innerHTML = CREO[t].map(([k, l, u, ph]) => `<div
    class="mini"><span class="lib"><label for="cr-${k}">${l}</label></span>
    <span class="in"><input type="text" inputmode="decimal" autocomplete="off" step="any" id="cr-${k}" data-c="${
    k}" placeholder="${ph || ''}"><i>${u}</i></span></div>`).join('') + sens;
  crApercu();
}
function crMesure() {
  const m = {t: crType()};
  for (const e of $$('#cr-champs [data-c]')) m[e.dataset.c] = valeur(e.value);
  return m;
}
let crN = 0;
async function crDemande() {
  if (location.protocol === 'file:') return null;
  try {
    const r = await fetch('/creo', {method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...params(), creo: crMesure()})});
    return r.ok ? await r.json() : null;
  } catch (e) { return null; }
}
async function crApercu() {
  const n = ++crN, vide = !$$('#cr-champs input').some(e => e.value.trim());
  const r = await crDemande();
  if (n !== crN || !r) return;
  $('#cr-depuis').textContent = r.depuis || '';
  $('#cr-apercu').textContent = vide || r.err ? '' : '→ ' + r.txt;
  $('#cr-err').textContent = vide ? '' : [r.err, ...(r.warn || [])]
    .filter(Boolean).join('\n');
}
async function crAjout() {
  const r = await crDemande();
  if (!r) return;
  if (r.err) { $('#cr-err').textContent = r.err; return; }
  if (r.r0 != null) $('[name=r0]').value = r.r0;
  SG.push({t: 'cyl', L: 20, a: 0, nr: '', ps: 8, s0: 0, n: '', inc: '',
    cut: '', cv: '', ...r.seg});
  formes(); calc();
  toast('Ajouté en F' + SG.length + ' : ' + r.txt
    + (r.warn && r.warn.length ? ' (voir l\'avertissement)' : ''));
  for (const e of $$('#cr-champs input')) e.value = '';
  crApercu();
  if (r.warn && r.warn.length) $('#cr-err').textContent = r.warn.join('\n');
  const p = $('#cr-champs input'); if (p) p.focus();
}
$('#creo').addEventListener('change', e => {
  if (e.target.name === 'cr-t') { crChamps(); $('#cr-champs input').focus(); }
  else crApercu();
});
$('#creo').addEventListener('input', e => { if (e.target.dataset.c) crApercu(); });
$('#creo').addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.dataset.c) { e.preventDefault(); crAjout(); }
});
$('#cr-ajout').onclick = crAjout;

/* ---------- nervures ---------- */
function nervs() {
  $('#nervs').innerHTML = NV.length ? NV.map((g, i) => `<div class="forme"
    style="--z:${NERV}" data-i="${i}"><div class="l1"><span class="num">N${
    i + 1}</span><span class="nerv-titre" style="flex:1;font-weight:600">${
    +g.n > 1 ? esc(g.n) + ' nervures' : 'Nervure'}</span><span class="outils"><button
    type="button" data-a="x" title="Supprimer" aria-label="Supprimer N${
    i + 1}">&times;</button></span></div><div class="det"
    style="border-top:0;padding-top:0;margin-top:6px">${
    mini(NV, i, 't', 'Épaisseur début', 'mm', '', '', 'n_t')}${mini(NV, i,
    't2', 'Épaisseur fin', 'mm', '= début', '', 'n_t')}${mini(NV, i, 'n',
    'Nombre', '×', '', '', 'n_n')}${mini(NV, i, 'a', 'Angle de départ', '°',
    '', '', 'n_a')}${mini(NV, i, 'z1', 'De z', 'mm', 'bas', '', 'n_z')}${
    mini(NV, i, 'z2', 'À z', 'mm', 'haut', '', 'n_z')}${mini(NV, i, 'r1',
    'De rayon', 'mm', 'axe', '', 'n_r')}${mini(NV, i, 'r2', 'À rayon', 'mm',
    'bord', '', 'n_r')}${mini(NV, i, 'j', 'Jeu', 'mm', '', '', 'n_j')
    }</div></div>`).join('')
    : '<p class="vide-liste">Aucune nervure.</p>';
  badge();
}
$('#nervs').addEventListener('input', e => {
  const f = e.target.closest('.forme'), k = e.target.dataset.k;
  if (!f || !k) return;
  const g = NV[+f.dataset.i];
  if (!g) return;
  g[k] = valeur(e.target.value);
  if (k === 'n') {
    const t = f.querySelector('.nerv-titre');
    if (t) t.textContent = +e.target.value > 1 ? e.target.value + ' nervures' : 'Nervure';
  }
});
$('#nervs').addEventListener('click', e => {
  const b = e.target.closest('button[data-a]');
  if (!b) return;
  NV.splice(+b.closest('.forme').dataset.i, 1); nervs(); calc();
});
$('#ajout-nerv').onclick = () => {
  NV.push({t: 4, t2: '', n: 6, a: 0, z1: '', z2: '', r1: '', r2: '', j: 0});
  nervs(); calc();
};
function listeNerv() {                 // [{a, pts: [[s, r, z, h]]}]
  const out = [];
  for (const g of Q.nerv || []) for (const a of g.a) out.push({a, pts: g.pts});
  return out;
}

/* ---------- règles ---------- */
$('#syntaxe').innerHTML = REGLES.map(([c, t]) =>
  `<dt><button type="button" data-c="${c}">${c}</button></dt>
   <dd>${t}</dd>`).join('');
$('#syntaxe').addEventListener('click', e => {
  const b = e.target.closest('button[data-c]');
  if (!b) return;
  const ta = $('#regles'), v = ta.value, p = ta.selectionStart;
  const sep = p && !/\s$/.test(v.slice(0, p)) ? ' ' : '';
  ta.value = v.slice(0, p) + sep + b.dataset.c + v.slice(p);
  ta.focus(); ta.selectionStart = ta.selectionEnd = p + sep.length +
    b.dataset.c.length;
  badge(); planifie();
});

/* ---------- calcul dans les champs : 35/2, 17,5, (80-6)/2, pi*10 ---------- */
function calcTexte(v) {         // texte du champ -> nombre en texte, ou null
  const s = String(v == null ? '' : v).trim().toLowerCase()
    .replace(/,/g, '.').replace(/π/g, 'pi').replace(/[×x]/g, '*')
    .replace(/÷/g, '/').replace(/\s+/g, '');
  if (!s) return '';
  let i = 0;
  const nombre = () => {
    if (s.startsWith('pi', i)) { i += 2; return Math.PI; }
    const m = /^(\d+\.?\d*|\.\d+)(e[-+]?\d+)?/.exec(s.slice(i));
    if (!m) throw 0;
    i += m[0].length; return +m[0];
  };
  const facteur = () => {
    if (s[i] === '-') { i++; return -facteur(); }
    if (s[i] === '+') { i++; return facteur(); }
    if (s[i] === '(') {
      i++; const v = somme(); if (s[i++] !== ')') throw 0; return v;
    }
    return nombre();
  };
  const produit = () => {
    let v = facteur();
    while (s[i] === '*' || s[i] === '/') v = s[i++] === '*' ? v * facteur()
      : v / facteur();
    return v;
  };
  const somme = () => {
    let v = produit();
    while (s[i] === '+' || s[i] === '-') v = s[i++] === '+' ? v + produit()
      : v - produit();
    return v;
  };
  try {
    const r = somme();
    return i === s.length && Number.isFinite(r) ? String(+r.toFixed(6))
      : null;
  } catch (e) { return null; }
}
function valeur(v) {            // valeur a utiliser (calculee si possible)
  const r = calcTexte(v);
  return r === null ? v : r;
}
function calculeChamp(e) {      // remplace « 35/2 » par « 17.5 » dans le champ
  const r = calcTexte(e.value);
  e.classList.toggle('faux', r === null);
  e.title = r === null ? 'Calcul non compris : nombres, + - * / ( ) et pi'
    : '';
  if (r !== null && r !== e.value.trim()) {
    e.value = r; e.dispatchEvent(new Event('input', {bubbles: true}));
  }
}
const CHAMP = 'input[inputmode=decimal]';
document.addEventListener('change', e => {
  if (e.target.matches(CHAMP)) calculeChamp(e.target);
}, true);
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.matches(CHAMP)) calculeChamp(e.target);
}, true);
document.addEventListener('input', e => {
  if (e.target.matches(CHAMP) && calcTexte(e.target.value) !== null)
    e.target.classList.remove('faux');
}, true);

$('#p-rb').addEventListener('input', e => {   // rayon -> diametre
  const v = calcTexte(e.target.value);
  if (v) $('#p-d').value = String(+(2 * v).toFixed(6));
});
function syncRayon() {                         // diametre -> rayon
  const v = calcTexte($('#p-d').value);
  if (v && document.activeElement !== $('#p-rb'))
    $('#p-rb').value = String(+(v / 2).toFixed(6));
}

/* ---------- échanges avec Python ---------- */
function params() {
  const o = {man: [...man], segs: SG, nerv: NV, regles: $('#regles').value};
  for (const e of $$('aside [name]')) {
    if (e.type === 'radio') { if (e.checked) o[e.name] = e.value; }
    else o[e.name] = e.type === 'checkbox' ? e.checked
      : e.matches(CHAMP) ? valeur(e.value) : e.value;
  }
  return o;
}
async function demande(url, signal) {
  if (location.protocol === 'file:') throw new Error('Page ouverte en '
    + 'double-cliquant sur le fichier : lance « python billes.py » et '
    + 'utilise l\'adresse qu\'il affiche (http://127.0.0.1:8765).');
  const ac = new AbortController();
  let timeout = false;
  const onAbort = () => ac.abort();
  if (signal) {
    if (signal.aborted) ac.abort();
    else signal.addEventListener('abort', onAbort, {once: true});
  }
  const minuterie = setTimeout(() => { timeout = true; ac.abort(); }, 30000);
  let rep, txt;
  try {
    rep = await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      signal: ac.signal,
      body: JSON.stringify(params())
    });
    txt = await rep.text();
  } catch (e) {
    if (timeout) throw new Error('Le programme Python ne répond pas depuis '
      + '30 s. Ferme la fenêtre noire, relance billes.py (la dernière '
      + 'version) et recharge la page (F5).');
    if (e.name === 'AbortError') throw e;
    throw new Error('Impossible de joindre le programme Python à l\'adresse '
      + location.host + '. La fenêtre noire est-elle toujours ouverte ? '
      + 'Si oui, relance billes.py et recharge la page (F5).');
  } finally {
    clearTimeout(minuterie);
    if (signal) signal.removeEventListener('abort', onAbort);
  }
  if (!rep.ok) throw new Error('Le programme Python a répondu une erreur '
    + rep.status + ' sur ' + url + ' : ' + txt.slice(0, 160));
  try { return JSON.parse(txt); }
  catch (e) {
    throw new Error('Réponse illisible du programme Python sur ' + url
      + ' (version de billes.py différente de la page ?) : « '
      + txt.slice(0, 120) + ' »');
  }
}
const post = url => demande(url).catch(e => {
  bandeauErreur(e.message); return {err: [e.message]};
});
function planifie() {
  document.body.classList.toggle('opt', params().mode === 'opt');
  clearTimeout(tm); tm = setTimeout(calc, params().mode === 'opt' ? 400
    : 220);
}
let ctrl = null;
async function calc() {
  const n = ++seq;
  if (ctrl) ctrl.abort();
  ctrl = new AbortController();
  document.body.classList.add('calcul');
  let r;
  try {
    r = await demande('/calc', ctrl.signal);
  } catch (e) {
    if (e.name === 'AbortError') return;
    if (n === seq) document.body.classList.remove('calcul');
    return bandeauErreur(e.message);
  }
  if (n !== seq) return;
  document.body.classList.remove('calcul');
  if (r.abandon) return;
  effaceErreur();
  affiche(r);
}
function affiche(r) {
  Q = r; B = r.billes || []; lignes(); bilan(); dessine(); crApercu();
  syncRayon(); contact();
}
function lignes() {
  const m = new Map();
  for (const b of B) {
    const o = m.get(b[0]) || {b, n: 0, g: 0};
    o.n++; if (b[6] % 3 === 0) o.g++;
    m.set(b[0], o);
  }
  LIGNES = [...m.values()];
}
function bilan() {
  const g = B.filter(b => b[6] % 3 === 0).length;
  $('#m-gard').textContent = B.length ? `${g} / ${B.length}` : '0';
  $('#m-enl').textContent = B.length - g;
  $('#m-rang').textContent = LIGNES.length;
  $('#m-chev').textContent = Q.chev || 0;
  $('#b-chev').classList.toggle('alerte', (Q.chev || 0) > 0);
  $('#m-jeu').textContent = Q.jeu == null ? '–' : nf(Q.jeu) + ' mm';
  const re = (Q.err || []).filter(t => t.startsWith('ligne'));
  $('#regerr').textContent = re.join('\n');
  $('#msg').textContent = [Q.info, ...(Q.err || []).filter(t =>
    !t.startsWith('ligne')), ...(Q.warn || [])].filter(Boolean).join('\n');
  $('#annul').disabled = !man.size;
  $('#annul').textContent = man.size ? `Annuler les clics (${man.size})`
    : 'Annuler les clics';
}

/* ---------- outils de dessin ---------- */
function toile(id) {
  const c = $(id), r = devicePixelRatio || 1, W = c.clientWidth || 0,
        H = c.clientHeight || 0;
  c.width = Math.max(1, Math.round(W * r));
  c.height = Math.max(1, Math.round(H * r));
  const x = c.getContext('2d');
  x.setTransform(r, 0, 0, r, 0, 0);
  x.font = '12px ' + getComputedStyle(document.body).fontFamily;
  x.textBaseline = 'alphabetic';
  return [x, W, H];
}
function vide(x, W, H) {
  if (W < 40 || H < 30) return;
  x.fillStyle = GRIS; x.textAlign = 'center';
  x.fillText('Ajoutez une forme au profil pour placer des billes.',
    W / 2, H / 2);
}
function trait(x, a, b, c, d) {
  x.beginPath(); x.moveTo(a, b); x.lineTo(c, d); x.stroke();
}
function hachures(x) {
  const c = document.createElement('canvas'); c.width = c.height = 9;
  const g = c.getContext('2d');
  g.strokeStyle = '#A3AEB9'; g.lineWidth = 1;
  g.beginPath(); g.moveTo(0, 9); g.lineTo(9, 0);
  g.moveTo(-1, 1); g.lineTo(1, -1); g.moveTo(8, 10); g.lineTo(10, 8);
  g.stroke();
  return x.createPattern(c, 'repeat');
}
function bille(x, X, Y, rx, ry, b) {
  if (!Number.isFinite(X) || !Number.isFinite(Y)) return;
  const r1 = Number.isFinite(rx) ? Math.max(rx, 1.2) : 1.2;
  const r2 = Number.isFinite(ry) ? Math.max(ry, 1.2) : 1.2;
  x.beginPath(); x.ellipse(X, Y, r1, r2, 0, 0, 2 * Math.PI);
  if (b[6] % 3 === 0) {
    x.fillStyle = zc(b[10]); x.fill();
    if (b[6] === 3) { x.strokeStyle = ROUGE; x.lineWidth = 2; x.stroke(); }
  } else {
    x.strokeStyle = b[6] === 2 ? ROUGE : b[6] === 4 ? NERV : ENLEVE;
    x.lineWidth = 1.4; x.stroke();
  }
}

/* ---------- vue en coupe (dessin technique) ---------- */
function coupe() {
  const [x, W, H] = toile('#cp'), pr = Q.prof || [];
  HIT_CP = [];
  if (W < 40 || H < 40) return;
  if (!pr.length) return vide(x, W, H);
  const d = +params().d || 1, ext = params().side !== 'int';
  const pts = [...pr, ...B.map(b => [b[5], b[4]])];
  const R = Math.max(1e-3, mx(pts.map(p => Math.abs(p[0]))) + d);
  const za = mn(pts.map(p => p[1])) - d;
  const zb = mx(pts.map(p => p[1])) + d;
  const k = Math.max(1e-4, Math.min((W - 110) / (2 * R),
    (H - 70) / (zb - za || 1)));
  const X = r => W / 2 + r * k, Y = z => H / 2 - 10 - (z - (za + zb) / 2) * k;
  const z0 = pr[0][1], z1 = pr[pr.length - 1][1], Ro = R + d;

  x.fillStyle = hachures(x);
  for (const s of [1, -1]) {
    x.beginPath();
    x.moveTo(X(ext ? 0 : s * Ro), Y(z0));
    pr.forEach(p => x.lineTo(X(s * p[0]), Y(p[1])));
    x.lineTo(X(ext ? 0 : s * Ro), Y(z1));
    x.closePath(); x.fill();
  }
  x.strokeStyle = ENCRE; x.lineWidth = 2; x.lineJoin = 'round';
  for (const s of [1, -1]) {
    x.beginPath();
    pr.forEach((p, i) => x[i ? 'lineTo' : 'moveTo'](X(s * p[0]), Y(p[1])));
    x.stroke();
  }
  x.strokeStyle = GRIS; x.lineWidth = 1;
  x.setLineDash([16, 3, 2, 3]);
  trait(x, X(0), Y(zb) - 14, X(0), Y(za) + 10);
  x.setLineDash([]);

  for (const L of LIGNES) {
    const b = L.b, r = d / 2 * k;
    for (const s of [1, -1]) {
      const cx = X(s * b[5]), cy = Y(b[4]);
      x.beginPath(); x.arc(cx, cy, Math.max(r, 1.5), 0, 2 * Math.PI);
      if (L.g) { x.fillStyle = zc(b[10], 0, .92); x.fill(); }
      else { x.strokeStyle = ENLEVE; x.lineWidth = 1.3; x.stroke(); }
      if (r > 4) {
        x.strokeStyle = L.g ? 'rgba(255,255,255,.8)' : ENLEVE;
        x.lineWidth = 1;
        trait(x, cx - r * .45, cy, cx + r * .45, cy);
        trait(x, cx, cy - r * .45, cx, cy + r * .45);
      }
      HIT_CP.push([cx, cy, Math.max(r, 7), L]);
    }
  }
  x.fillStyle = x.strokeStyle = LAITON;
  x.textAlign = 'left'; x.lineWidth = 1;
  (Q.bornes || []).forEach((p, i) => {
    const px = X(Math.abs(p[0])), py = Y(p[1]), lx = W / 2 + R * k + 14;
    x.beginPath(); x.arc(px, py, 3, 0, 2 * Math.PI); x.fill();
    x.setLineDash([2, 3]); trait(x, px + 4, py, lx - 4, py);
    x.setLineDash([]); x.fillText('F' + (i + 1), lx, py + 4);
  });

  const r0 = Math.abs(pr[0][0]);
  if (r0 > 0) {
    const yd = Math.min(H - 12, Y(Math.min(za + d, z0)) + 30);
    x.strokeStyle = ENCRE; x.fillStyle = ENCRE; x.lineWidth = 1;
    trait(x, X(-r0), Y(z0) + 4, X(-r0), yd + 5);
    trait(x, X(r0), Y(z0) + 4, X(r0), yd + 5);
    trait(x, X(-r0), yd, X(r0), yd);
    for (const [a, s] of [[X(-r0), 1], [X(r0), -1]]) {
      x.beginPath(); x.moveTo(a, yd); x.lineTo(a + 8 * s, yd - 3);
      x.lineTo(a + 8 * s, yd + 3); x.closePath(); x.fill();
    }
    const t = 'Ø ' + nf(2 * r0), w = x.measureText(t).width + 8;
    x.fillStyle = '#F7F8F9'; x.fillRect(W / 2 - w / 2, yd - 15, w, 13);
    x.fillStyle = ENCRE; x.textAlign = 'center';
    x.fillText(t, W / 2, yd - 4);
  }
}

/* ---------- vue 3D ---------- */
function vue3d() {
  const [x, W, H] = toile('#v3');
  HIT_3D = [];
  if (W < 40 || H < 40) return;
  if (!B.length) return vide(x, W, H);
  const d = +params().d || 1;
  const cy = Math.cos(vue.yaw), sy = Math.sin(vue.yaw);
  const cp = Math.cos(vue.pit), sp = Math.sin(vue.pit);
  const Z = B.map(b => b[4]);
  const zm = (mn(Z) + mx(Z)) / 2;
  const ext = Math.max(1e-3, mx(B.map(b => b[5])),
    mx(Z.map(z => Math.abs(z - zm)))) + d;
  const k = Math.min(W, H) / 2.4 / ext * vue.zoom;
  const proj = (X, Y, z) => {
    const x1 = X * cy - Y * sy, y1 = X * sy + Y * cy;
    return [W / 2 + x1 * k, H / 2 - (z * cp - y1 * sp) * k,
            y1 * cp + z * sp];
  };
  x.strokeStyle = GRIS; x.lineWidth = 1; x.setLineDash([16, 3, 2, 3]);
  const a = proj(0, 0, mn(Z) - zm - 2 * d),
        b = proj(0, 0, mx(Z) - zm + 2 * d);
  trait(x, a[0], a[1], b[0], b[1]); x.setLineDash([]);
  const items = B.map(b => {
    const t = b[2] * Math.PI / 180;
    return [...proj(b[5] * Math.cos(t), b[5] * Math.sin(t), b[4] - zm), b];
  });
  for (const n of listeNerv()) {
    const t = n.a * Math.PI / 180, L = n.pts.filter((p, i, T) =>
      !T[i - 1] || p[1] !== T[i - 1][1] || p[2] !== T[i - 1][2]);
    for (let i = 1; i < L.length; i++) {
      const [, ra, za, ha] = L[i - 1], [, rb, zb, hb] = L[i];
      const A = proj(ra * Math.cos(t), ra * Math.sin(t), za - zm),
            C = proj(rb * Math.cos(t), rb * Math.sin(t), zb - zm);
      items.push([A[0], A[1], (A[2] + C[2]) / 2, null, C, (ha + hb) / 2]);
    }
  }
  items.sort((p, q) => q[2] - p[2]).forEach(([X, Y, p, b, C, h]) => {
    x.beginPath();
    if (!b) {
      x.moveTo(X, Y); x.lineTo(C[0], C[1]); x.lineCap = 'round';
      x.lineWidth = Math.max(2.5, 2 * h * k); x.strokeStyle = NERV;
      x.stroke(); return;
    }
    if (b[6] % 3) {
      x.arc(X, Y, 1.4, 0, 2 * Math.PI); x.fillStyle = '#B9C2CB'; x.fill();
      HIT_3D.push([X, Y, 5, b]);
      return;
    }
    const r = Math.max(1.5, d / 2 * k);
    HIT_3D.push([X, Y, Math.max(r, 5), b]);
    x.arc(X, Y, r, 0, 2 * Math.PI);
    x.fillStyle = zc(b[10], -16 * p / ext); x.fill();
    if (r > 3) { x.strokeStyle = zc(b[10], -14, .5); x.lineWidth = .8;
                 x.stroke(); }
  });
}

/* ---------- vue développée ---------- */
let M = null;
const pdev = b => [62 + b[2] * M.kx, 14 + (M.s1 - b[3]) * M.ky];
function developpe() {
  const [x, W, H] = toile('#dev');
  HIT_DEV = [];
  if (W < 120 || H < 50) { M = null; return; }
  if (!B.length) { M = null; return vide(x, W, H); }
  const d = +params().d || 1, S = B.map(b => b[3]);
  const s0 = mn(S) - d, s1 = mx(S) + d;
  M = {kx: (W - 104) / 360, ky: (H - 36) / Math.max(s1 - s0, 1e-3), s1};
  x.textAlign = 'center';
  for (let a = 0; a <= 360; a += 45) {
    const X = 62 + a * M.kx;
    x.strokeStyle = a % 180 ? '#DDE2E7' : '#C7CED6'; x.lineWidth = 1;
    trait(x, X, 4, X, H - 20);
    x.fillStyle = GRIS; x.fillText(a + '°', X, H - 6);
  }
  x.setLineDash([5, 4]); x.strokeStyle = LAITON; x.fillStyle = LAITON;
  x.textAlign = 'left';
  (Q.bornes || []).forEach((p, i) => {
    const Y = 14 + (s1 - p[2]) * M.ky;
    if (Y < 2 || Y > H - 20) return;
    trait(x, 62, Y, W - 34, Y);
    x.fillText('F' + (i + 1), W - 30, Y + 4);
  });
  x.setLineDash([]);
  const pat = hachures(x), X0 = 62, X1 = 62 + 360 * M.kx;
  x.save(); x.beginPath(); x.rect(X0, 0, X1 - X0, H - 20); x.clip();
  for (const n of listeNerv()) {
    const pt = n.pts.map(([s, r, , h]) => [Math.asin(Math.min(1, h /
      Math.max(r, 1e-9))) * 180 / Math.PI, s]);
    if (pt.length < 2) continue;
    for (const dec of [-360, 0, 360]) {
      x.beginPath();
      pt.forEach(([w, s], i) => x[i ? 'lineTo' : 'moveTo'](X0 + (n.a - w
        + dec) * M.kx, 14 + (M.s1 - s) * M.ky));
      for (const [w, s] of [...pt].reverse())
        x.lineTo(X0 + (n.a + w + dec) * M.kx, 14 + (M.s1 - s) * M.ky);
      x.closePath(); x.fillStyle = 'rgba(168,122,36,.18)'; x.fill();
      x.fillStyle = pat; x.fill();
      x.strokeStyle = NERV; x.lineWidth = 1.2; x.stroke();
    }
  }
  for (const b of B) {
    const [X, Y] = pdev(b);
    const rx = b[5] > 1e-6 ? (d / 2 / b[5] * 180 / Math.PI * M.kx) : (180 * M.kx);
    const ry = d / 2 * M.ky;
    bille(x, X, Y, rx, ry, b);
    HIT_DEV.push([X, Y, Math.max(Math.min(rx, 40), ry, 6), b]);
  }
  x.restore();
  x.textAlign = 'right';
  let yPrec = -99;
  for (const L of LIGNES) {
    const Y = pdev(L.b)[1];
    if (Math.abs(Y - yPrec) < 12) continue;
    yPrec = Y; x.fillStyle = GRIS; x.fillText('R' + L.b[0], 30, Y + 4);
  }
}
function dessine() { coupe(); vue3d(); developpe(); }

/* ---------- survol, clic, rotation ---------- */
function proche(liste, e) {
  const r = e.target.getBoundingClientRect(), px = e.clientX - r.left,
        py = e.clientY - r.top;
  let best = null, bd = Infinity;
  for (const h of liste) {
    const q = (h[0] - px) ** 2 + (h[1] - py) ** 2;
    if (q < bd && q <= h[2] * h[2] * 1.4) { bd = q; best = h; }
  }
  return best;
}
function bulle(e, txt) {
  const el = $('#bulle');
  if (!txt) { el.style.display = 'none'; return; }
  el.textContent = txt; el.style.display = 'block';
  const l = Math.min(e.clientX + 14, innerWidth - el.offsetWidth - 8);
  let y = e.clientY + 16;
  if (y + el.offsetHeight > innerHeight - 8) y = e.clientY - el.offsetHeight - 10;
  el.style.left = Math.max(8, l) + 'px';
  el.style.top = Math.max(8, y) + 'px';
}
const ETATS = ['gardée', 'enlevée par règle', 'enlevée au clic',
               'remise au clic', 'enlevée par une nervure'];
const texteBille = b => b && `Rangée ${b[0]}, bille ${b[1]} (F${b[10]}) : `
  + `${nf(b[2])}°, z = ${nf(b[4])} mm, ${ETATS[b[6]] || ''}`;
function basculer(b) {                  // enlever / remettre une bille
  if (b[6] === 4) {
    toast('Cette bille est sous une nervure : modifiez ou supprimez la nervure pour la remettre.');
    return;
  }
  const c = b[0] + ':' + b[1];
  man.has(c) ? man.delete(c) : man.add(c);
  calc();
}
function devant(e) {                    // bille 3D visible sous la souris
  const r = e.target.getBoundingClientRect(), px = e.clientX - r.left,
        py = e.clientY - r.top;
  for (let i = HIT_3D.length - 1; i >= 0; i--) {   // dessinees de l'arriere
    const [X, Y, R, b] = HIT_3D[i];                 // vers l'avant
    if ((X - px) ** 2 + (Y - py) ** 2 <= R * R) return b;
  }
  return null;
}
$('#dev').addEventListener('mousemove', e => {
  const h = proche(HIT_DEV, e);
  bulle(e, texteBille(h && h[3]));
});
$('#dev').addEventListener('click', e => {
  const h = proche(HIT_DEV, e);
  if (h) basculer(h[3]);
});
let clic3d = null;
$('#v3').addEventListener('click', e => {
  if (bouge > 4) return;                // c'etait une rotation
  const b = devant(e);
  if (!b) return;
  clearTimeout(clic3d);
  clic3d = setTimeout(() => basculer(b), 230);   // laisse passer le double-clic
});
$('#v3').addEventListener('mousemove', e => {
  if (!drag) bulle(e, texteBille(devant(e)));
});
$('#cp').addEventListener('mousemove', e => {
  const h = proche(HIT_CP, e), L = h && h[3];
  bulle(e, L && `Rangée ${L.b[0]} (F${L.b[10]}) : r = ${nf(L.b[5])} mm,` +
    ` z = ${nf(L.b[4])} mm, ${L.g} / ${L.n} billes gardées`);
});
for (const c of ['#dev', '#cp', '#v3']) $(c).addEventListener('mouseleave',
  () => bulle(null, ''));
$('#v3').addEventListener('mousedown', e => {
  drag = [e.clientX, e.clientY]; bouge = 0; bulle(e, '');
});
addEventListener('mouseup', () => drag = null);
addEventListener('mousemove', e => {
  if (!drag) return;
  bouge += Math.abs(e.clientX - drag[0]) + Math.abs(e.clientY - drag[1]);
  vue.yaw += (e.clientX - drag[0]) / 120;
  vue.pit = Math.max(-1.5, Math.min(1.5, vue.pit + (e.clientY - drag[1])
    / 120));
  drag = [e.clientX, e.clientY]; vue3d();
});
$('#v3').addEventListener('wheel', e => {
  e.preventDefault();
  vue.zoom = Math.max(.3, Math.min(8, vue.zoom * (e.deltaY < 0 ? 1.12
    : 1 / 1.12)));
  vue3d();
}, {passive: false});
$('#v3').addEventListener('dblclick', () => {
  clearTimeout(clic3d);
  vue = {yaw: .6, pit: -.45, zoom: 1}; vue3d();
});
const RO = new ResizeObserver(dessine);
RO.observe($('main'));

/* ---------- actions ---------- */
function toast(t) {
  const el = $('#toast'); el.textContent = t; el.classList.add('on');
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('on'),
    4500);
}
$('#export').onclick = async () => {
  seq++; if (ctrl) ctrl.abort();
  const r = await post('/export');
  document.body.classList.remove('calcul');
  if (r.billes && !r.abandon) { effaceErreur(); affiche(r); }
  toast(r.fichier ? 'Fichier exporté' + (r.unite === 'in' ? ' en pouces'
    : ' en mm') + ' : ' + r.fichier
    : 'Rien à exporter : aucune bille gardée.');
};
$('#annul').onclick = () => { man.clear(); calc(); };
$('#quit').onclick = () => {
  clearTimeout(tm); seq++; if (ctrl) ctrl.abort(); RO.disconnect();
  fetch('/stop', {method: 'POST', body: '{}'}).catch(() => {});
  document.body.innerHTML = '<div class="fin"><div><h2>Programme ' +
    'arrêté</h2><p>Relancez billes.py pour reprendre.</p></div></div>';
};
$('aside').addEventListener('input', e => {
  if (e.target.closest('#v-ia') || e.target.closest('#creo')) return;
  if (e.target.closest('#calc')) return contact();
  if (e.target.id === 'regles') badge();
  if (!e.target.closest('#formes')) planifie();
});

/* ---------- aide au réglage (calcul fait par Python) ---------- */
async function contact() {
  if (location.protocol === 'file:') return;
  const v = k => valeur($('#c-' + k).value), p = params(), d = +p.d || 0;
  const auto = LIGNES.length ? LIGNES[0].b[5] : (+p.r0 || 0)
    + (d / 2 - (+p.p || 0)) * (p.side === 'int' ? -1 : 1);
  $('#c-R').placeholder = 'auto : ' + nf(auto);
  let r;
  try {
    const resp = await fetch('/contact', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({d, R: v('R') === '' ? auto : v('R'), j: v('j'),
        N: v('N')})
    });
    if (!resp.ok) return;
    r = await resp.json();
  } catch (e) { return; }
  $('#c-err').textContent = r.err || '';
  $('#c-res').innerHTML = (r.res || []).map(([t, x, u]) =>
    `<tr${x == null ? ' class="alerte"' : ''}><td>${esc(t)}</td><td>${
    x == null ? '' : nf(x) + (u ? ' ' + esc(u) : '')}</td></tr>`).join('');
}
contact();

/* ---------- assistant IA interne (Open WebUI) ---------- */
const LIEN_ASSISTANT = (($('#lien-assistant') || {}).textContent || '')
  .replace(/[\s'"‘’“”«»;<>]+/g, ' ').trim().split(' ')[0] || '';
const memo = {
  lire(k, d) { try { const v = localStorage.getItem('billes.' + k);
    return v === null ? d : v; } catch (e) { return d; } },
  ecrire(k, v) { try { localStorage.setItem('billes.' + k, v); }
    catch (e) {} }
};
$('#ia-url').value = memo.lire('url', '') || LIEN_ASSISTANT;
$('#ia-modele').value = memo.lire('modele', '');
$('#ia-manuel').checked = memo.lire('manuel', '1') === '1';
$('#ia-temp').checked = memo.lire('temp', '0') === '1';
$('#v-ia').addEventListener('input', e => {
  const t = e.target;
  if (t.id === 'ia-url') memo.ecrire('url', t.value.trim());
  if (t.id === 'ia-modele') memo.ecrire('modele', t.value.trim());
  if (t.id === 'ia-manuel') memo.ecrire('manuel', t.checked ? '1' : '0');
  if (t.id === 'ia-temp') memo.ecrire('temp', t.checked ? '1' : '0');
});
let GUIDE_CACHE = null;
async function lireGuide() {
  if (GUIDE_CACHE !== null) return GUIDE_CACHE;
  if (location.protocol === 'file:') return '';
  try {
    const r = await fetch('/guide');
    if (r.ok) { GUIDE_CACHE = await r.text(); return GUIDE_CACHE; }
  } catch (e) {}
  return '';
}
lireGuide();
function contexte() {
  const g = B.filter(b => b[6] % 3 === 0).length, P = params(),
        MAXR = 150;
  const rangs = LIGNES.slice(0, MAXR).map(L => `R${L.b[0]} F${L.b[10]} z=${
    nf(L.b[4])} r=${nf(L.b[5])} ${L.g}/${L.n}`).join('\n');
  return `[Contexte billes.py]\nBilan : ${g} billes gardées sur ${B.length
    }, ${LIGNES.length} rangées, ${Q.chev || 0} chevauchement(s), jeu mini ${
    Q.jeu == null ? '–' : nf(Q.jeu) + ' mm'}.\nRangées (n°, forme, hauteur z `
    + `du centre, rayon des centres, billes gardées / total) :\n${rangs}${
    LIGNES.length > MAXR ? `\n… (${LIGNES.length - MAXR} rangées de plus)`
    : ''}\nRéglages :\n${JSON.stringify(P)}`;
}
async function messageIA() {
  const manuel = $('#ia-manuel').checked ? await lireGuide() : '';
  const dem = $('#ia-dem').value.trim() || '(à compléter)';
  return (manuel ? manuel.trim() + '\n\n---\n\n' : '') + contexte()
    + '\n\nMa demande : ' + dem;
}
async function copier(t) {
  try { await navigator.clipboard.writeText(t); return true; }
  catch (e) {
    const ta = document.createElement('textarea');
    ta.value = t; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (x) {}
    ta.remove(); return ok;
  }
}
$('#ia-envoyer').onclick = async () => {
  let url = $('#ia-url').value.trim();
  if (!url) {
    $('#ia-msg').textContent = 'Indique d\'abord l\'adresse du site interne.';
    return $('#ia-url').focus();
  }
  if (!/^[a-z]+:\/\//i.test(url)) url = 'https://' + url;
  let u;
  try { u = new URL(url); }
  catch (e) {
    $('#ia-msg').textContent = 'Adresse du site invalide : ' + url;
    return;
  }
  const msg = await messageIA(), copie = await copier(msg);
  const m = $('#ia-modele').value.trim();
  if (m) u.searchParams.set('model', m);
  if ($('#ia-temp').checked) u.searchParams.set('temporary-chat', 'true');
  const dansAdresse = encodeURIComponent(msg).length < 6000;
  if (dansAdresse) u.searchParams.set('q', msg);
  const fen = window.open(u.toString(), '_blank', 'noopener');
  if (!fen) {
    $('#ia-msg').textContent = copie
      ? 'Fenêtre bloquée par le navigateur : autorise les pop-ups, ou ouvre le site et colle le message (déjà copié, Ctrl+V).'
      : 'Fenêtre bloquée par le navigateur : utilise « Copier seulement » puis colle le message dans le site.';
    return;
  }
  $('#ia-msg').textContent = dansAdresse
    ? 'Assistant ouvert, ta demande est déjà dans la zone de message.'
    : copie ? 'Assistant ouvert. Le message (mini manuel + pièce + demande) '
      + 'est copié : colle-le dans la zone de message (Ctrl+V).'
    : 'Assistant ouvert, mais la copie a échoué : utilise « Copier '
      + 'seulement ».';
};
function telecharge(nom, txt) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], {type: 'text/plain;charset=utf-8'}));
  a.download = nom; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
$('#ia-dl-msg').onclick = async () => {
  telecharge('message_billes.txt', await messageIA());
  $('#ia-msg').textContent = 'Message téléchargé : joins le fichier ou '
    + 'colle son contenu dans l\'assistant.';
};
$('#ia-dl-man').onclick = async () => {
  telecharge('ASSISTANT_IA.md', await lireGuide());
  $('#ia-msg').textContent = 'Mini manuel téléchargé.';
};
$('#ia-copier').onclick = async () => {
  const ok = await copier(await messageIA());
  $('#ia-msg').textContent = ok ? 'Message copié : colle-le dans '
    + 'l\'assistant (Ctrl+V).' : 'La copie a échoué.';
};

/* réponse de l'assistant : blocs ```regles et ```json */
const NOMS = {d: 'diamètre', p: 'enfoncement', side: 'côté', mode: 'mode',
  jeu: 'jeu mini', marge: 'marge', pt: 'pas entre billes', q: 'quinconce',
  a0: 'angle de départ', span: 'secteur', axe: 'axe Creo', unite: 'unité Creo',
  nom: 'nom du fichier', r0: 'rayon de départ', z0: 'hauteur de départ'};
function appliquer(txt) {
  const blocs = [...txt.matchAll(/```([^\n`]*)\n([\s\S]*?)```/g)];
  let js = null, reg = [];
  for (const [, rawLang, c] of blocs) {
    const l = rawLang.trim().toLowerCase();
    if (/^json\b/.test(l) || (!l && c.trim().startsWith('{'))) js = c;
    else if (!l || /^(r[eè]gles?|rules?|txt|text)\b/.test(l)) reg.push(c);
  }
  if (!blocs.length && txt.trim().startsWith('{')) js = txt;
  let o = {};
  if (js) {
    try { o = JSON.parse(js); }
    catch (e) { return 'Le bloc json est mal écrit : ' + e.message; }
    if (!o || typeof o !== 'object' || Array.isArray(o))
      return 'Le bloc json doit contenir un objet { ... }.';
  }
  if (!js && !reg.length) return 'Aucun bloc ```regles ou ```json trouvé '
    + 'dans la réponse.';
  const fait = [];
  if (Array.isArray(o.segs)) {
    SG = o.segs.map(g => ({t: 'cyl', L: 20, a: 0, nr: '', ps: 8, s0: 0, n: '',
      inc: '', cut: '', cv: '', ...g}));
    fait.push(`profil (${SG.length} forme${SG.length > 1 ? 's' : ''})`);
  }
  if (Array.isArray(o.nerv)) {
    NV = o.nerv.map(g => ({t: 4, t2: '', n: 1, a: 0, z1: '', z2: '', r1: '',
      r2: '', j: 0, ...g}));
    fait.push(`${NV.length} groupe(s) de nervures`);
  }
  if (Array.isArray(o.man)) { man = new Set(o.man.map(String));
    fait.push('clics'); }
  const ta = $('#regles');
  if (typeof o.regles === 'string') { ta.value = o.regles;
    fait.push('règles remplacées'); }
  const ajout = [o.regles_ajout, ...reg].filter(x => typeof x === 'string'
    && x.trim()).map(x => x.trim());
  if (ajout.length) {
    ta.value = (ta.value.trim() ? ta.value.trimEnd() + '\n' : '')
      + ajout.join('\n');
    fait.push(`${ajout.join('\n').split('\n').length} ligne(s) de règles`);
  }
  for (const e of $$('aside [name]')) {
    if (!(e.name in o)) continue;
    const v = o[e.name];
    if (e.type === 'radio') e.checked = String(v) === e.value;
    else if (e.type === 'checkbox') e.checked = !!v;
    else e.value = v;
    if (e.type !== 'radio' || e.checked) fait.push(NOMS[e.name] || e.name);
  }
  formes(); nervs(); badge(); planifie();
  return fait.length ? 'Appliqué : ' + fait.join(', ') + '.'
    : 'Rien à appliquer dans cette réponse.';
}
$('#ia-appliquer').onclick = () => {
  const t = $('#ia-rep').value;
  $('#ia-retour').textContent = t.trim() ? appliquer(t)
    : 'Colle d\'abord la réponse de l\'assistant.';
};

/* la page parle-t-elle à la bonne version de billes.py ? */
const VERSION = '4.2';
if (location.protocol !== 'file:') Promise.race([
  fetch('/ping').then(r => r.text()),
  new Promise(ok => setTimeout(() => ok('MUET'), 5000))])
  .then(t => {
    if (t === 'MUET') return bandeauErreur('Le programme Python ne répond '
      + 'pas (souvent une ancienne version de billes.py restée bloquée). '
      + 'Ferme toutes les fenêtres noires de Python, relance la dernière '
      + 'version de billes.py, puis recharge la page (F5).', true);
    let v = null;
    try { v = JSON.parse(t).version; } catch (e) {}
    if (v !== VERSION) bandeauErreur('Une ancienne version de billes.py '
      + 'tourne à cette adresse (' + (v || 'version inconnue') + ', la page '
      + 'attend la ' + VERSION + '). Ferme toutes les fenêtres noires de '
      + 'Python, remplace billes.py par la dernière version, puis relance-le.',
      true);
  }).catch(() => {});

formes(); nervs(); crChamps();
requestAnimationFrame(() => { dessine(); calc(); });
</script>
</body>
</html>
'''


PAGE3D = r'''<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bêta 3D : billes entre deux parois</title>
<style>
:root{
  --acier:#E2E6EA; --plan:#F7F8F9; --blanc:#FFFFFF; --encre:#1C2632;
  --gris:#5D6A77; --trait:#C7CED6; --prusse:#1F4E79; --laiton:#A87A24;
  --rouge:#B5302A;
  --f:"Bahnschrift","DIN Alternate","DIN 2014","Roboto Condensed",
      "Arial Narrow",Arial,sans-serif;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;font:14px/1.4 var(--f);color:var(--encre);background:var(--acier);
  display:grid;grid-template-columns:340px minmax(0,1fr);
  font-variant-numeric:tabular-nums}
button,input{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--prusse);outline-offset:1px}
aside{background:var(--plan);border-right:1px solid var(--trait);height:100vh;
  overflow:auto;padding:15px 18px 30px}
h1{font-size:20px;font-weight:600;margin:0;line-height:1.15}
.sous{color:var(--gris);margin:4px 0 6px;font-size:13px}
.beta{display:inline-block;background:var(--laiton);color:#fff;font-size:11px;
  font-weight:700;padding:1px 6px;border-radius:3px;margin-right:6px}
a{color:var(--prusse)}
h3{font-size:13.5px;font-weight:600;margin:20px 0 6px}
.aide{color:var(--gris);font-size:12.5px;margin:8px 0 0}
.ligne{display:flex;align-items:center;justify-content:space-between;gap:12px;
  min-height:36px;padding:3px 0;font-size:13.5px}
.ligne+.ligne{border-top:1px solid #E6E9EC}
.in{display:flex;align-items:center;background:var(--blanc);width:118px;
  flex:none;border:1px solid var(--trait);border-radius:3px}
.in:focus-within{border-color:var(--prusse);box-shadow:0 0 0 2px rgba(31,78,121,.15)}
.in input{flex:1;min-width:0;width:100%;border:0;background:none;
  padding:5px 7px;outline:none;text-align:right}
.in input::placeholder{color:#9AA5B1}
.in i{font-style:normal;color:var(--gris);padding-right:7px;font-size:12px}
input.faux{color:var(--rouge);font-weight:600}
.seg{display:flex;border:1px solid var(--trait);border-radius:3px;
  overflow:hidden;background:var(--blanc);flex:none}
.seg label{position:relative;cursor:pointer}
.seg input{position:absolute;opacity:0;inset:0;cursor:pointer}
.seg span{display:block;text-align:center;padding:5px 11px;font-size:13px;
  color:var(--gris)}
.seg label+label span{border-left:1px solid var(--trait)}
.seg input:checked+span{background:var(--prusse);color:#fff}
.btn{border:1px solid var(--trait);background:var(--blanc);padding:7px 12px;
  border-radius:3px;cursor:pointer;font-size:13.5px;text-decoration:none;
  color:var(--encre);white-space:nowrap}
.btn:hover{border-color:var(--gris)}
.btn.prim{background:var(--prusse);border-color:var(--prusse);color:#fff;
  font-weight:600}
.btn.large{width:100%;margin-top:14px;padding:9px}
main{display:grid;height:100vh;min-height:0;padding:10px;gap:10px;
  grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);
  grid-template-rows:auto minmax(0,1fr)}
.barre{grid-column:1/3;display:flex;flex-wrap:wrap;align-items:center;
  gap:6px 22px;background:var(--plan);border:1px solid var(--trait);
  border-radius:3px;padding:9px 14px}
.mesure b{display:block;font-size:21px;font-weight:600;line-height:1.1}
.mesure span{font-size:12.5px;color:var(--gris)}
.mesure.alerte b{color:var(--rouge)}
.actions{margin-left:auto;display:flex;gap:6px}
#msg{flex-basis:100%;margin:0;color:var(--laiton);font-size:12.5px;
  white-space:pre-line}
#msg:empty{display:none}
#msg.err{color:var(--rouge);font-weight:600}
.panneau{background:var(--plan);border:1px solid var(--trait);border-radius:3px;
  display:flex;flex-direction:column;min-height:0}
.panneau header{display:flex;justify-content:space-between;gap:12px;
  align-items:baseline;padding:7px 11px;border-bottom:1px solid var(--trait)}
.panneau h2{font-size:15px;margin:0;font-weight:600}
.panneau header small{color:var(--gris);font-size:12.5px;text-align:right}
.corps{position:relative;flex:1;min-height:0}
.calcul .corps{opacity:.5}
.corps canvas{position:absolute;inset:0;width:100%;height:100%}
#v3{cursor:grab}
#occupe{position:absolute;inset:0;display:none;place-items:center;z-index:2;
  font-size:15px;font-weight:600;color:var(--prusse)}
.calcul #occupe{display:grid}
.duo{display:flex;gap:4px;flex:none}
.duo .in{width:76px}
.tete{display:flex;justify-content:flex-end;gap:4px;font-size:11.5px;color:var(--gris);
  margin:-2px 0 -4px}
.tete span{width:76px;text-align:center}
.nerv{border:1px solid var(--trait);border-radius:3px;background:var(--blanc);
  padding:2px 9px 6px;margin:8px 0}
.nerv .titre{display:flex;justify-content:space-between;align-items:center;
  font-weight:600;font-size:13px;padding:5px 0 2px}
.nerv .ligne{min-height:32px;font-size:13px}
.btn.petit{padding:3px 9px;font-size:12.5px}
.btn.lien{border:0;background:none;color:var(--rouge);padding:2px 4px}
.seg.large{display:flex;width:100%;margin:2px 0 6px}
.seg.large label{flex:1}
select{font:inherit;color:inherit;border:1px solid var(--trait);border-radius:3px;
  background:var(--blanc);padding:4px 5px}
.paroi{border:1px solid var(--trait);border-radius:3px;background:var(--blanc);
  padding:4px 9px 8px;margin:8px 0}
.paroi .ptitre{display:flex;justify-content:space-between;align-items:center;
  padding:3px 0 4px;font-size:13.5px}
.coche{display:block;font-size:13px;margin:2px 0 4px}
.fo{display:grid;grid-template-columns:24px 1fr 76px 62px 22px;gap:4px;
  align-items:center;padding:5px 0;border-top:1px solid #E6E9EC}
.fo .num{font-weight:600;font-size:12px;color:var(--gris)}
.fo .in{width:auto}
.fo .arret{grid-column:2/6;display:flex;gap:4px;align-items:center;font-size:12px;
  color:var(--gris)}
.fo .arret .in{width:76px}
.fo .btn.lien{font-size:16px;padding:0}
.boutons{display:flex;gap:6px;margin-top:8px;flex-wrap:wrap}
#toast{position:fixed;right:16px;bottom:16px;max-width:520px;
  background:var(--encre);color:#fff;padding:10px 14px;border-radius:3px;
  font-size:13.5px;opacity:0;transition:opacity .2s;pointer-events:none}
#toast.on{opacity:1}
</style>
</head>
<body>
<aside>
  <h1>Billes entre deux parois</h1>
  <p class="sous"><span class="beta">BÊTA</span>Remplissage 3D en plusieurs
    couches, cylindres ou cônes · <a href="/">page principale</a></p>

  <h3>Le volume à remplir</h3>
  <div class="seg large" role="radiogroup" aria-label="Forme du volume">
    <label><input type="radio" name="forme" value="simple" checked><span>Cylindres, cônes</span></label>
    <label><input type="radio" name="forme" value="libre"><span>Profils libres</span></label></div>
  <div id="f-libre" hidden>
  <div class="ligne"><label for="p-entree">Les billes arrivent par</label><select
    id="p-entree" name="entree"><option value="int">l'alésage</option><option
    value="haut">le haut</option><option value="bas">le bas</option><option
    value="tout">partout</option></select></div>
  <p class="aide" style="margin-top:2px">Une poche derrière un passage plus
    étroit qu'une bille reste vide (en rouge dans la coupe).</p>
  <div class="paroi" id="w-int"></div>
  <div class="paroi" id="w-ext"></div>
  <p class="aide">Formes comme sur la page principale, de bas en haut. Arc :
    rayon, angle + bombé (vers l'axe), − creux. Haut et bas fermés par un
    trait droit entre les deux parois.</p>
  </div>
  <div id="f-simple">
  <div class="tete"><span>en bas</span><span>en haut</span></div>
  <div class="ligne"><label for="p-di">Ø intérieur</label><span class="duo"><span
    class="in"><input id="p-di" name="di" value="60" placeholder="0 = sans"><i>mm</i></span><span
    class="in"><input id="p-di2" name="di2" placeholder="= bas"><i>mm</i></span></span></div>
  <div class="ligne"><label for="p-de">Ø extérieur</label><span class="duo"><span
    class="in"><input id="p-de" name="de" value="100"><i>mm</i></span><span
    class="in"><input id="p-de2" name="de2" placeholder="= bas"><i>mm</i></span></span></div>
  <div class="ligne"><label for="p-h">Hauteur</label><span class="in"><input
    id="p-h" name="h" value="40"><i>mm</i></span></div>
  <div class="ligne"><label for="p-z0">Départ en z</label><span class="in"><input
    id="p-z0" name="z0" value="0"><i>mm</i></span></div>
  </div>

  <h3>La bille</h3>
  <div class="ligne"><label for="p-d">Diamètre (Ø)</label><span class="in"><input
    id="p-d" name="d" value="5"><i>mm</i></span></div>
  <div class="ligne"><label for="p-rb">soit un rayon de</label><span class="in"><input
    id="p-rb" value="2.5"><i>mm</i></span></div>
  <div class="ligne"><label for="p-jeu">Jeu entre billes</label><span class="in"><input
    id="p-jeu" name="jeu" value="0.2"><i>mm</i></span></div>
  <div class="ligne"><label for="p-jp">Jeu aux parois</label><span class="in"><input
    id="p-jp" name="jp" value="0"><i>mm</i></span></div>

  <div id="retraits">
  <h3>Enlever des billes</h3>
  <div class="ligne"><label for="p-a0">Garder à partir de</label><span class="in"><input
    id="p-a0" name="a0" value="0"><i>°</i></span></div>
  <div class="ligne"><label for="p-span">sur un secteur de</label><span class="in"><input
    id="p-span" name="span" value="360"><i>°</i></span></div>
  <div id="nervs"></div>
  <div class="boutons"><button type="button" class="btn petit" id="ajnerv">+ Nervure</button>
    <button type="button" class="btn petit" id="annclic" disabled>Annuler les clics</button></div>
  <p class="aide">Clic sur une bille dans la vue 3D : enlevée. Re-clic : remise.
    Le placement est gardé : enlever ne refait pas le calcul long.</p>
  </div>

  <h3>Export Creo</h3>
  <div class="ligne">Axe de la pièce<div class="seg">
    <label><input type="radio" name="axe" value="Z" checked><span>Z</span></label>
    <label><input type="radio" name="axe" value="X"><span>X</span></label>
    <label><input type="radio" name="axe" value="Y"><span>Y</span></label></div></div>
  <div class="ligne">Unité du modèle<div class="seg">
    <label><input type="radio" name="unite" value="mm" checked><span>mm</span></label>
    <label><input type="radio" name="unite" value="in"><span>pouce</span></label></div></div>
  <div class="ligne"><label for="p-nom">Nom du fichier</label><span class="in"><input
    id="p-nom" name="nom" value="billes_3d" style="text-align:left"><i>.pts</i></span></div>

  <button type="button" class="btn prim large" id="go">Calculer (Entrée)</button>
  <p class="aide">Les champs acceptent un calcul : 100/2, (80-6)/2, 17,5.
    Le calcul essaie plusieurs rangements (couches qui suivent les parois,
    empilement compact) et garde celui qui place le plus de billes, sans
    chevauchement. Compter quelques secondes, jusqu'à une minute pour un
    très gros volume.</p>
</aside>

<main>
  <div class="barre">
    <div class="mesure"><b id="m-n">–</b><span>billes gardées</span></div>
    <div class="mesure"><b id="m-enl">–</b><span>enlevées</span></div>
    <div class="mesure"><b id="m-taux">–</b><span>du volume rempli</span></div>
    <div class="mesure"><b id="m-c">–</b><span>couches</span></div>
    <div class="mesure" id="b-chev"><b id="m-chev">–</b><span>chevauchements</span></div>
    <div class="mesure"><b id="m-jeu">–</b><span>jeu mini entre billes</span></div>
    <div class="actions">
      <a class="btn" href="/dl/pts3d" id="dl">Télécharger le .pts</a>
      <button type="button" class="btn prim" id="export">Exporter le .pts</button>
    </div>
    <p id="msg"></p>
  </div>
  <section class="panneau">
    <header><h2>Vue 3D</h2><small><label><input type="checkbox" id="quart"
      checked> ouvrir un quart</label> · clic : enlever/remettre ·
      double-clic : recentrer</small></header>
    <div class="corps"><div id="occupe">Calcul en cours…</div>
      <canvas id="v3"></canvas></div>
  </section>
  <section class="panneau">
    <header><h2>Coupe</h2><small>plan passant par l'axe : billes coupées
      à leur vraie taille, enlevées en contour</small></header>
    <div class="corps"><canvas id="cp"></canvas></div>
  </section>
</main>
<div id="toast" role="status"></div>

<script>
'use strict';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const VERSION = '__VERSION__';
const ZONES = [[208,59,30],[39,64,40],[163,42,30],[282,26,40],[16,50,42],[197,24,38]];
const coul = (k, dl = 0) => { const [h, s, l] = ZONES[k % ZONES.length];
  return `hsl(${h},${s}%,${Math.max(8, Math.min(88, l + dl))}%)`; };
const nf = v => v == null || !Number.isFinite(+v) ? '–'
  : (+v).toLocaleString('fr-FR', {maximumFractionDigits: 2});
let R = null, vue = {yaw: .6, pit: -.5, zoom: 1}, drag = null, ctrl = null;

/* ---------- calcul dans les champs : 35/2, 17,5, (80-6)/2, pi*10 ---------- */
function calcTexte(v) {
  const s = String(v == null ? '' : v).trim().toLowerCase().replace(/,/g, '.')
    .replace(/π/g, 'pi').replace(/[×x]/g, '*').replace(/÷/g, '/')
    .replace(/\s+/g, '');
  if (!s) return '';
  let i = 0;
  const nombre = () => {
    if (s.startsWith('pi', i)) { i += 2; return Math.PI; }
    const m = /^(\d+\.?\d*|\.\d+)(e[-+]?\d+)?/.exec(s.slice(i));
    if (!m) throw 0;
    i += m[0].length; return +m[0];
  };
  const facteur = () => {
    if (s[i] === '-') { i++; return -facteur(); }
    if (s[i] === '+') { i++; return facteur(); }
    if (s[i] === '(') { i++; const v = somme(); if (s[i++] !== ')') throw 0; return v; }
    return nombre();
  };
  const produit = () => { let v = facteur();
    while (s[i] === '*' || s[i] === '/') v = s[i++] === '*' ? v * facteur() : v / facteur();
    return v; };
  const somme = () => { let v = produit();
    while (s[i] === '+' || s[i] === '-') v = s[i++] === '+' ? v + produit() : v - produit();
    return v; };
  try { const r = somme();
    return i === s.length && Number.isFinite(r) ? String(+r.toFixed(6)) : null;
  } catch (e) { return null; }
}
const valeur = v => { const r = calcTexte(v); return r === null ? v : r; };
function calculeChamp(e) {
  if (e.name === 'nom') return;
  const r = calcTexte(e.value);
  e.classList.toggle('faux', r === null);
  if (r !== null && r !== e.value.trim()) {
    e.value = r; e.dispatchEvent(new Event('input', {bubbles: true}));
  }
}
const CHAMPS = 'aside .in input';
document.addEventListener('change', e => { if (e.target.matches(CHAMPS)) calculeChamp(e.target); }, true);
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.matches(CHAMPS)) { calculeChamp(e.target); calculer(); }
}, true);
$('#p-rb').addEventListener('input', e => {
  const v = calcTexte(e.target.value); if (v) $('#p-d').value = String(+(2 * v).toFixed(6));
});
$('#p-d').addEventListener('input', e => {
  const v = calcTexte(e.target.value); if (v) $('#p-rb').value = String(+(v / 2).toFixed(6));
});

/* ---------- profils libres : deux parois, formes de bas en haut ---------- */
const TYP = {cyl: ['Cylindre', 'Longueur'], cone: ['Cône', 'Longueur'],
  plat: ['Zone plate', 'Longueur'], arc: ['Arc', 'Rayon']};
const forme = (t, L, a = 0) => ({t, L: String(L), a: String(a), cut: '', cv: ''});
const PR = {
  int: {aucune: false, d0: '60', z0: '0', segs: [forme('cyl', 40)]},
  ext: {d0: '100', z0: '0', segs: [forme('cyl', 30), forme('arc', 10, 90)]}
};
const att = v => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
function paroi(w) {
  const p = PR[w], sans = w === 'int' && p.aucune;
  $('#w-' + w).innerHTML = `<div class="ptitre"><b>Paroi ${w === 'int' ? 'intérieure'
    : 'extérieure'}</b><button type="button" class="btn petit" data-a="prendre"
    title="Reprendre le dernier profil calculé sur la page principale">← page principale</button></div>`
    + (w === 'int' ? `<label class="coche"><input type="checkbox" data-k="aucune"${
      sans ? ' checked' : ''}> aucune : le volume va jusqu'à l'axe</label>` : '')
    + (sans ? '' : `<div class="ligne"><label>Départ : Ø, z</label><span class="duo"><span
      class="in"><input data-k="d0" value="${att(p.d0)}" aria-label="Ø de départ"><i>mm</i></span><span
      class="in"><input data-k="z0" value="${att(p.z0)}" aria-label="z de départ"><i>mm</i></span></span></div>`
    + p.segs.map((g, i) => `<div class="fo" data-i="${i}"><span class="num">F${i + 1}</span><select
      data-s="t" aria-label="Type de F${i + 1}">${Object.keys(TYP).map(t => `<option value="${t}"${
      t === g.t ? ' selected' : ''}>${TYP[t][0]}</option>`).join('')}</select><span class="in"><input
      data-s="L" value="${att(g.L)}" title="${TYP[g.t][1]}" aria-label="${TYP[g.t][1]}"><i>mm</i></span>${
      g.t === 'cone' || g.t === 'arc' ? `<span class="in"><input data-s="a" value="${att(g.a)
      }" title="Angle" aria-label="Angle"><i>°</i></span>` : '<span></span>'}<button type="button"
      class="btn lien" data-a="x" title="Supprimer F${i + 1}">×</button><div class="arret">s'arrête<select
      data-s="cut">${[['', g.t === 'arc' ? 'à son angle' : 'à sa longueur'], ['z', 'à la hauteur z ='],
      ['r', 'au rayon r =']].map(([v, t]) => `<option value="${v}"${v === (g.cut || '') ? ' selected'
      : ''}>${t}</option>`).join('')}</select>${g.cut ? `<span class="in"><input data-s="cv" value="${
      att(g.cv)}"><i>mm</i></span>` : ''}</div></div>`).join('')
    + `<div class="boutons"><button type="button" class="btn petit" data-a="ajout">+ Forme au-dessus</button></div>`);
}
function parois() { paroi('int'); paroi('ext'); }
$('#f-libre').addEventListener('input', e => {
  const b = e.target.closest('.paroi'); if (!b) return;
  const p = PR[b.id.slice(2)], k = e.target.dataset.k, s = e.target.dataset.s;
  if (k === 'aucune') { p.aucune = e.target.checked; return paroi('int'); }
  if (k) p[k] = e.target.value;
  if (s) {
    const g = p.segs[+e.target.closest('.fo').dataset.i];
    g[s] = e.target.value;
    if (s === 't') { if (g.t === 'arc' && !+g.a) g.a = '90';
      if (g.t === 'cone' && !+g.a) g.a = '30'; }
    if (s === 't' || s === 'cut') paroi(b.id.slice(2));
  }
});
$('#f-libre').addEventListener('click', async e => {
  const bt = e.target.closest('button[data-a]'), b = e.target.closest('.paroi');
  if (!bt || !b) return;
  const w = b.id.slice(2), p = PR[w], a = bt.dataset.a;
  if (a === 'ajout') { const der = p.segs[p.segs.length - 1];
    p.segs.push(der ? {...der} : forme('cyl', 10)); }
  if (a === 'x') p.segs.splice(+bt.closest('.fo').dataset.i, 1);
  if (a === 'prendre') {
    try {
      const r = await (await fetch('/profil')).json();
      if (r.err) return toast(r.err);
      Object.assign(p, {aucune: false, d0: String(+(2 * r.r0).toFixed(6)), z0: String(r.z0),
        segs: r.segs.map(g => ({...g, t: g.t || 'cyl', L: String(g.L == null ? '' : g.L),
          a: String(g.a == null ? 0 : g.a), cut: g.cut || '', cv: String(g.cv == null ? '' : g.cv)}))});
      toast('Profil de la page principale repris (' + p.segs.length + ' formes).');
    } catch (x) { return toast('Programme Python injoignable.'); }
  }
  paroi(w);
});
function modeForme() {
  const libre = ($('[name=forme]:checked') || {}).value === 'libre';
  $('#f-libre').hidden = !libre; $('#f-simple').hidden = libre;
}
$$('[name=forme]').forEach(e => e.addEventListener('change', () => { modeForme(); calculer(); }));
$('#p-entree').addEventListener('change', calculer);
function profilEnvoye(p) {
  if (p.aucune) return {aucune: true};
  return {d0: valeur(p.d0), z0: valeur(p.z0), segs: p.segs.map(g => {
    const o = {...g}; for (const k of ['L', 'a', 'cv']) o[k] = valeur(g[k]); return o; })};
}
parois(); modeForme();

/* ---------- nervures (bandes de matière qui enlèvent des billes) ---------- */
const CH_NERV = [['n', 'Nombre sur le tour', '', '3'], ['a', 'Angle de la 1re', '°', '0'],
  ['t', 'Épaisseur en bas', 'mm', '4'], ['t2', 'Épaisseur en haut', 'mm', ''],
  ['j', 'Jeu autour', 'mm', '0'], ['z1', 'De z', 'mm', ''], ['z2', 'à z', 'mm', ''],
  ['r1', 'Du rayon', 'mm', ''], ['r2', 'au rayon', 'mm', '']];
function ajouteNervure() {
  const b = document.createElement('div'); b.className = 'nerv';
  b.innerHTML = '<div class="titre"><span></span><button type="button" '
    + 'class="btn lien" title="Supprimer cette nervure">Supprimer</button></div>'
    + CH_NERV.map(([k, t, u, v]) => `<div class="ligne"><label>${t}</label><span class="in">`
      + `<input data-n="${k}" value="${v}" placeholder="${k === 't2' ? '= bas' : u ? 'tout' : ''}">`
      + `<i>${u}</i></span></div>`).join('');
  b.querySelector('button').onclick = () => { b.remove(); numerote(); bientot(); };
  $('#nervs').append(b); numerote();
}
function numerote() { $$('.nerv .titre span').forEach((e, i) => e.textContent = 'Nervure ' + (i + 1)); }
$('#ajnerv').onclick = () => { ajouteNervure(); bientot(); };

/* ---------- clics dans la vue 3D : billes enlevées / remises ---------- */
let MAN = new Set(), CLE = null;
function majClics() {
  $('#annclic').disabled = !MAN.size;
  $('#annclic').textContent = MAN.size ? `Annuler les clics (${MAN.size})` : 'Annuler les clics';
}
$('#annclic').onclick = () => { MAN.clear(); majClics(); calculer(); };

function params() {
  const o = {};
  for (const e of $$('aside [name]')) {
    if (e.type === 'radio') { if (e.checked) o[e.name] = e.value; }
    else o[e.name] = e.name === 'nom' || e.tagName === 'SELECT' ? e.value : valeur(e.value);
  }
  if (o.forme === 'libre') { o.pint = profilEnvoye(PR.int); o.pext = profilEnvoye(PR.ext); }
  o.nerv = $$('.nerv').map(b => { const g = {};
    for (const e of b.querySelectorAll('[data-n]')) g[e.dataset.n] = valeur(e.value);
    return g; });
  o.man = [...MAN]; o.cle_man = CLE;
  return o;
}
function toast(t) {
  const el = $('#toast'); el.textContent = t; el.classList.add('on');
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove('on'), 4500);
}
function message(t, err) { $('#msg').textContent = t || ''; $('#msg').classList.toggle('err', !!err); }

/* un retrait modifié : nouveau calcul (rapide, le placement est gardé) */
let tmRet = null;
function bientot() { clearTimeout(tmRet); tmRet = setTimeout(calculer, 350); }
$('#retraits').addEventListener('input', e => {
  if (e.target.matches('input') && calcTexte(e.target.value) !== null) bientot();
});

/* ---------- calcul (Python) avec avancement ---------- */
async function calculer() {
  clearTimeout(tmRet);
  if (ctrl) ctrl.abort();
  const ac = ctrl = new AbortController();
  const tmOcc = setTimeout(() => document.body.classList.add('calcul'), 200);
  const suivi = setInterval(async () => {
    try {
      const p = await (await fetch('/progres3d')).json();
      if (p.billes != null) $('#occupe').textContent = `Calcul en cours… essai ${
        p.passe || 1} sur ${p.passes || 3}, ${p.billes.toLocaleString('fr-FR')} billes`;
    } catch (e) {}
  }, 400);
  let r;
  try {
    const rep = await fetch('/calc3d', {method: 'POST', signal: ac.signal,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(params())});
    r = await rep.json();
  } catch (e) {
    if (e.name !== 'AbortError') message('Impossible de joindre le programme Python : '
      + 'la fenêtre noire est-elle ouverte ? Relance-le puis recharge la page.', true);
    return;
  } finally {
    clearInterval(suivi); clearTimeout(tmOcc);
    if (ac === ctrl) { document.body.classList.remove('calcul');
      $('#occupe').textContent = 'Calcul en cours…'; }
  }
  if (ac !== ctrl || r.abandon) return;
  if (r.err) { message((Array.isArray(r.err) ? r.err.join('\n') : r.err)
    + (r.warn && r.warn.length ? '\n' + r.warn.join(' ; ') : ''), true); return; }
  if (r.cle !== CLE) { MAN.clear(); CLE = r.cle; }     // nouveau placement : clics perdus
  majClics();
  R = r; bilan(); dessine();
}
function bilan() {
  const enl = R.total - R.n;
  $('#m-n').textContent = nf(R.n); $('#m-enl').textContent = nf(enl);
  $('#m-taux').textContent = nf(R.taux) + ' %';
  $('#m-c').textContent = R.couches; $('#m-chev').textContent = R.chev;
  $('#b-chev').classList.toggle('alerte', R.chev > 0);
  $('#m-jeu').textContent = R.jeu == null ? '–' : nf(R.jeu) + ' mm';
  message(`Rangement retenu : ${R.methode} (essais : ${R.essais.map(e =>
    e[0] + ' ' + nf(e[1])).join(', ')}). `
    + (R.repris ? `Placement repris (calculé en ${nf(R.temps_placement)} s).`
      : `Calcul en ${nf(R.temps)} s.`)
    + (R.nexclus ? '\nZone trop étroite depuis l\'entrée : laissée vide (en rouge dans la coupe).' : '')
    + (R.warn && R.warn.length ? '\nAttention : ' + R.warn.join(' ; ') : '')
    + (R.dmin == null ? '' : `\nDistance mini entre 2 centres : ${nf(R.dmin)} mm `
    + `→ dans Creo, une sphère de rayon ${nf(R.dmin / 2)} mm maxi ne touche pas sa voisine.`));
}
$('#go').onclick = calculer;
$('#export').onclick = async () => {
  try {
    const r = await (await fetch('/export3d', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(params())})).json();
    toast(r.fichier ? `Fichier exporté (${nf(r.n)} points) : ${r.fichier}` : r.err);
  } catch (e) { toast('Programme Python injoignable.'); }
};

/* ---------- dessins ---------- */
const GARDE = s => s === 0 || s === 3;
function toile(id) {
  const c = $(id), k = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  c.width = Math.max(1, Math.round(W * k)); c.height = Math.max(1, Math.round(H * k));
  const x = c.getContext('2d'); x.setTransform(k, 0, 0, k, 0, 0);
  return [x, W, H];
}
let VUS = [];                                    // billes dessinées (pour le clic)
function vue3d() {
  const [x, W, H] = toile('#v3');
  VUS = [];
  if (!R || W < 40) return;
  const [ib, ih, eb, eh, z0, Hp] = R.piece, d = R.d, zm = z0 + Hp / 2, Re = Math.max(eb, eh);
  const cy = Math.cos(vue.yaw), sy = Math.sin(vue.yaw), cp = Math.cos(vue.pit), sp = Math.sin(vue.pit);
  const k = Math.min(W, H) / 2.3 / Math.max(Re, Hp / 2) * vue.zoom;
  const proj = (X, Y, Z) => { const x1 = X * cy - Y * sy, y1 = X * sy + Y * cy;
    return [W / 2 + x1 * k, H / 2 - ((Z - zm) * cp - y1 * sp) * k, y1 * cp + (Z - zm) * sp]; };
  const quart = $('#quart').checked;
  const cache = (X, Y) => quart && -X * sy - Y * cy   // quart face a nous
    > Math.SQRT1_2 * Math.hypot(X, Y);
  x.strokeStyle = '#9AA5B1'; x.lineWidth = 1;          // contours des parois
  const cercles = R.cercles || [[ib, z0], [ih, z0 + Hp], [eb, z0], [eh, z0 + Hp]];
  for (const [r, z] of cercles) if (r > 0) {
    x.beginPath();
    for (let i = 0; i <= 96; i++) { const t = 2 * Math.PI * i / 96,
        p = proj(r * Math.cos(t), r * Math.sin(t), z);
      if (cache(Math.cos(t), Math.sin(t))) x.moveTo(p[0], p[1]); else x.lineTo(p[0], p[1]); }
    x.stroke();
  }
  const L = [];
  R.points.forEach((p, i) => { if (!cache(p[0], p[1]))
    L.push([...proj(p[0], p[1], p[2]), p[3], p[4], i]); });
  L.sort((a, b) => b[2] - a[2]);
  const r = Math.max(1.2, d / 2 * k), ext = Math.max(Re, Hp / 2), pt = Math.max(1, r * .3);
  for (const [X, Y, p, c, s] of L) {
    x.beginPath();
    if (GARDE(s)) {
      x.arc(X, Y, r, 0, 2 * Math.PI); x.fillStyle = coul(c, -16 * p / ext); x.fill();
      if (r > 3) { x.strokeStyle = 'rgba(28,38,50,.35)'; x.lineWidth = .7; x.stroke(); }
    } else if (s === 2) {                        // enlevee au clic : contour
      x.arc(X, Y, r * .9, 0, 2 * Math.PI); x.strokeStyle = 'rgba(181,48,42,.7)';
      x.lineWidth = 1; x.stroke();
    } else { x.arc(X, Y, pt, 0, 2 * Math.PI); x.fillStyle = 'rgba(93,106,119,.35)'; x.fill(); }
  }
  VUS = L.map(([X, Y, p, c, s, i]) => [X, Y, s, i]); VUS.rayon = [r, pt];
}
function coupeLibre(x, W, H) {
  const [, , , Re, z0, Hp] = R.piece, d = R.d, ep = Math.max(2, Re * .08);
  const k = Math.min((W - 40) / (2 * (Re + ep)), (H - 40) / (Hp + 2 * ep));
  const X = r => W / 2 + r * k, Y = z => H / 2 + (z0 + Hp / 2 - z) * k;
  const c = document.createElement('canvas'); c.width = c.height = 9;   // hachures
  const g = c.getContext('2d'); g.strokeStyle = '#A3AEB9';
  g.beginPath(); g.moveTo(0, 9); g.lineTo(9, 0); g.stroke();
  x.fillStyle = x.createPattern(c, 'repeat');
  x.fillRect(X(-Re - ep), Y(z0 + Hp + ep), 2 * (Re + ep) * k, (Hp + 2 * ep) * k);
  const C = R.contour, ent = $('#p-entree').value;
  for (const s of [1, -1]) {                       // le vide : la cavite
    x.beginPath(); C.forEach(([r, z], i) => i ? x.lineTo(X(s * r), Y(z)) : x.moveTo(X(s * r), Y(z)));
    x.closePath(); x.fillStyle = '#F7F8F9'; x.fill();
  }
  const porte = {int: ['int', 'axe'], haut: ['haut'], bas: ['bas']}[ent] || [];
  for (const s of [1, -1]) C.forEach(([r, z, n], i) => {
    if (n === 'axe') return;
    const [r2, z2] = C[(i + 1) % C.length];
    x.beginPath(); x.moveTo(X(s * r), Y(z)); x.lineTo(X(s * r2), Y(z2));
    x.strokeStyle = porte.includes(n) ? '#A87A24' : '#1C2632';
    x.lineWidth = porte.includes(n) ? 2.5 : 1.5; x.stroke();
  });
  x.fillStyle = 'rgba(181,48,42,.28)';             // poches inaccessibles
  const t = Math.max(1, R.hs * k);
  for (const [r, z] of R.exclus || []) for (const s of [1, -1])
    x.fillRect(X(s * r) - t / 2, Y(z) - t / 2, t, t);
  x.strokeStyle = '#5D6A77'; x.lineWidth = 1; x.setLineDash([16, 3, 2, 3]);
  x.beginPath(); x.moveTo(X(0), Y(z0 + Hp + ep) - 8); x.lineTo(X(0), Y(z0 - ep) + 8); x.stroke();
  x.setLineDash([]);
  for (const p of R.points) {
    const q = (d / 2) ** 2 - p[1] ** 2;
    if (q <= 0) continue;
    x.beginPath(); x.arc(X(p[0]), Y(p[2]), Math.max(.8, Math.sqrt(q) * k), 0, 2 * Math.PI);
    if (GARDE(p[4])) { x.fillStyle = coul(p[3]); x.fill(); }
    else { x.strokeStyle = '#9AA5B1'; x.lineWidth = .8; x.stroke(); }
  }
}
function coupe() {
  const [x, W, H] = toile('#cp');
  if (!R || W < 40) return;
  if (R.contour) return coupeLibre(x, W, H);
  const [ib, ih, eb, eh, z0, Hp] = R.piece, d = R.d, Re = Math.max(eb, eh),
    ep = Math.max(2, Re * .08);
  const k = Math.min((W - 40) / (2 * (Re + ep)), (H - 40) / Hp);
  const X = r => W / 2 + r * k, Y = z => H / 2 + (z0 + Hp / 2 - z) * k;
  const c = document.createElement('canvas'); c.width = c.height = 9;   // hachures
  const g = c.getContext('2d'); g.strokeStyle = '#A3AEB9';
  g.beginPath(); g.moveTo(0, 9); g.lineTo(9, 0); g.stroke();
  x.fillStyle = x.createPattern(c, 'repeat'); x.strokeStyle = '#1C2632'; x.lineWidth = 1.5;
  const bloc = P => { x.beginPath(); P.forEach(([r, z], i) => i ? x.lineTo(X(r), Y(z))
    : x.moveTo(X(r), Y(z))); x.closePath(); x.fill(); x.stroke(); };
  const zh = z0 + Hp;
  for (const s of [1, -1]) bloc([[s * eb, z0], [s * eh, zh], [s * (eh + ep), zh], [s * (eb + ep), z0]]);
  if (ib > 0 || ih > 0) bloc([[-ib, z0], [ib, z0], [ih, zh], [-ih, zh]]);
  x.strokeStyle = '#5D6A77'; x.lineWidth = 1; x.setLineDash([16, 3, 2, 3]);
  x.beginPath(); x.moveTo(X(0), Y(zh) - 12); x.lineTo(X(0), Y(z0) + 12); x.stroke();
  x.setLineDash([]);
  for (const p of R.points) {                      // billes coupees par le plan y = 0
    const q = (d / 2) ** 2 - p[1] ** 2;
    if (q <= 0) continue;
    x.beginPath(); x.arc(X(p[0]), Y(p[2]), Math.max(.8, Math.sqrt(q) * k), 0, 2 * Math.PI);
    if (GARDE(p[4])) { x.fillStyle = coul(p[3]); x.fill(); }
    else { x.strokeStyle = '#9AA5B1'; x.lineWidth = .8; x.stroke(); }
  }
}
function dessine() { vue3d(); coupe(); }
new ResizeObserver(dessine).observe($('main'));
$('#quart').onchange = vue3d;

/* clic sur une bille : la plus en avant sous le pointeur */
let tmClic = null;                               // un double-clic n'enleve rien
function clicBille(e) {
  if (!R) return;
  const b = $('#v3').getBoundingClientRect(), cx = e.clientX - b.left, cy = e.clientY - b.top;
  const [r, pt] = VUS.rayon || [0, 0];
  let choix = null;
  for (const [X, Y, s, i] of VUS) {               // de l'arriere vers l'avant
    const rr = GARDE(s) || s === 2 ? r : Math.max(pt, 3);
    if ((X - cx) ** 2 + (Y - cy) ** 2 <= rr * rr) choix = [s, i];
  }
  if (!choix) return;
  const [s, i] = choix;
  if (s === 4) { toast('Bille sous une nervure : change la nervure pour la remettre.'); return; }
  if (MAN.has(i)) MAN.delete(i); else MAN.add(i);
  R.points[i][4] = {0: 2, 2: 0, 1: 3, 3: 1}[s];  // tout de suite a l'ecran
  majClics(); dessine(); calculer();
}
$('#v3').addEventListener('mousedown', e => drag = [e.clientX, e.clientY, e.clientX, e.clientY]);
addEventListener('mouseup', e => {
  if (drag && Math.hypot(e.clientX - drag[2], e.clientY - drag[3]) < 4
      && e.target === $('#v3')) { const ev = {clientX: e.clientX, clientY: e.clientY};
    clearTimeout(tmClic); tmClic = setTimeout(() => clicBille(ev), 250); }
  drag = null;
});
addEventListener('mousemove', e => {
  if (!drag) return;
  vue.yaw += (e.clientX - drag[0]) / 120;
  vue.pit = Math.max(-1.5, Math.min(1.5, vue.pit + (e.clientY - drag[1]) / 120));
  drag[0] = e.clientX; drag[1] = e.clientY; vue3d();
});
$('#v3').addEventListener('wheel', e => { e.preventDefault();
  vue.zoom = Math.max(.3, Math.min(8, vue.zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12))); vue3d();
}, {passive: false});
$('#v3').addEventListener('dblclick', () => { clearTimeout(tmClic); vue = {yaw: .6, pit: -.5, zoom: 1}; vue3d(); });

if (location.protocol === 'file:') message('Page ouverte en double-cliquant : lance '
  + 'script.py et utilise l\'adresse qu\'il affiche, puis « Bêta 3D ».', true);
else fetch('/ping').then(r => r.json()).then(p => { if (p.version !== VERSION)
  message('Ancienne version de billes.py en marche (' + p.version + ') : ferme '
    + 'les fenêtres noires et relance la dernière version.', true); }).catch(() => {});
calculer();
</script>
</body>
</html>
'''


if __name__ == '__main__':
    lancer()
