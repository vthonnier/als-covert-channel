# Ce qu'il reste à faire (résumé consolidé, 2026-12-05)

> Contexte, le « trop près » : à 5 cm le capteur ne voit qu'une petite zone de
> l'écran, donc la moyenne pleine-trame est un mauvais modèle → gros résidu.
> Plus loin, il voit plus de l'écran → le modèle colle mieux. E8 teste
> justement ça (vraie vidéo à 5/35/55 cm) : si le résidu baisse avec la
> distance, l'hypothèse est confirmée. Piste associée : cacher le beacon dans
> les grandes variations naturelles de la vidéo (masquage perceptuel, A4).

## A. Améliorations (méthode / code)

| # | Amélioration | Pourquoi | État |
|---|---|---|---|
| A1 | **Baseline mesurée** : enregistrer une passe de référence (vidéo sans beacon) et soustraire cette trace capteur réelle au lieu de la luminance théorique | Réduit le résidu de ~6 % (capture gamma, non-linéarité, empreinte réelle) → video-aware 1/2 → 2/2 | codé (`beacon/baseline.py`, passes de référence dans le Beacon Lab), à valider sur vraie vidéo via B4 |
| A2 | **Modèle d'empreinte / distance** : exploiter `compensate_tiles` (déjà codé) et vérifier que le résidu baisse en s'éloignant | Le résidu 6 % vient en partie du « trop près » | partiellement là, à tester via E8 |
| A3 | **Amplitude plus forte (7–10 %)** | Met le beacon au-dessus du résidu ; borne haute de visibilité. Estimation : 7–8 %, voire 10 % de loin | déjà dans E8 (3/6/10 %) |
| A4 | **Contenu adaptatif / masquage perceptuel** : moduler plus fort là où la scène bouge déjà (scènes claires/agitées, fondus) et moins dans les scènes calmes | Grosses variations globales mais invisibles à l'œil, en exploitant la vidéo | à coder (idée dans le plan) |
| A5 | **Codage** : PN spreading / code correcteur / répétitions | Échanger du temps contre de la robustesse (surtout en portée) | PN existe, reste à combiner |
| A6 | **Vitesse (8-FSK rapide) + compromis portée** | 28 s au lieu de 113 s, mais décroche > 35 cm | E6 fait, à combiner avec A3/A5 |

## B. Nouvelles expériences (à lancer)

| # | Expérience | Question | État |
|---|---|---|---|
| B1 | **E8** (LOCK vs content-sync × distance × 3/6/10 %) | La sync-contenu tient-elle où le LOCK meurt ? Le résidu baisse-t-il en s'éloignant (A2) ? L'amplitude forte aide-t-elle (A3) ? | créé, à lancer |
| B2 | **E6 lampe OFF** | Refaire le 8-FSK rapide sans lampe → comparaison propre avec E1 (le run actuel était lampe ON) | à relancer |
| B3 | **E7 étendu** | n ≥ 10, + 2 clips (bright/dark/fast à déposer dans `experiments/videos/`), + amplitude | à faire |
| B4 | **Expérience baseline mesurée** (après A1) | Théorique vs mesurée sur vraie vidéo : de combien tombe le résidu / monte le taux de succès | créée (preset E9 : 2 passes de référence par setup, 5/35 cm, 3 %), à lancer |
| B5 | **Perception A/B** | Les gens voient-ils le beacon à 3 / 6 / 10 % ? (valide la furtivité de A3) | à faire |

## C. Livrables encore ouverts (hors « expériences »)

- **Démo de tracking bout-en-bout + contre-mesures** (serveur ID+device+time,
  rate-limit / quantization) — slide 11 #5, livrable du 4 déc, pas encore codé.
- **2 clips réels supplémentaires** (clair / sombre / rapide) pour E7 complet.

## Priorité

Priorité la plus rentable tout de suite : **lancer E8** (répond d'un coup à
A2, A3 et à la question LOCK-vs-sync), puis **coder A1** (baseline mesurée)
qui attaque directement le maillon faible identifié dans E7.

## Batch de campagnes (Beacon Lab → Campaigns → Batch)

Depuis le 2026-12-05, on ne teste plus que **sur vraie vidéo**, avec le meilleur
pipeline : chaque essai est décodé en aveugle (known start + LOCK), video-aware
(content-sync + empreinte par tuiles) et avec la **baseline mesurée**, à la
fois celle de son propre setup et celle du **setup de référence** de
l'expérience (*cross-setup* : une baseline enregistrée ailleurs marche-t-elle
encore ?). Les passes de baseline sont enregistrées automatiquement par le
runner (setup de référence d'abord, puis chaque setup).

| Preset | Couvre | Plan | Baseline (réf.) |
|---|---|---|---|
| E7b | B3 | tous les clips réels × 3/6 % × 5 cm, n = 10 | 1 passe / clip |
| E9 | B4 + A1 | 3 % × 5/35/55 cm, n = 5 | 35 cm |
| E10 | A6 + A3 | 8-FSK rapide × 3/6/10 % × 35/55/75 cm, n = 5 | 35 cm |
| E11 | A5 + A6 | 8-FSK rapide 6 % × 1 vs 3 répétitions × 55/75 cm, n = 5 | 55 cm |

« 📦 Create batch » crée les campagnes cochées (ou reprend celles qui ne sont
pas finies), « ▶ Run batch » les enchaîne dans une seule session plein écran.
Éclairage (2026-12-06) : plus de condition « lampe off ». Le vrai setup a toujours
une petite lumière ambiante stable (sans scintillement), jamais le noir : toutes les
campagnes du batch (et E8) utilisent `room_light: 'ambient'`.

Hors batch : B2 (E6 lampe OFF, vidéo grise) n'est plus prioritaire, B5
(perception) ne se mesure pas au téléphone. E8 n'est dans aucun résultat
trouvé (ni le repo ni la copie locale) : à confirmer avant de l'ajouter.
