# Update de projet : beacons lumineux lus par le capteur de luminosité

## 1. Objectif

Encoder dans une vidéo un identifiant invisible à l'œil, qui permette de distinguer deux vidéos identiques en apparence, en lisant uniquement le capteur de luminosité (ALS) d'un téléphone posé devant l'écran.

## 2. Principe retenu

Le capteur de luminosité est une photodiode large champ, lente et grossière. Il ne voit que la **luminance moyenne** de l'écran dans le temps. Les motifs spatiaux sont donc inutiles. Seule compte la **modulation temporelle de la luminance globale**.

Le beacon est une oscillation sinusoïdale lente et de faible amplitude de la luminosité de la vidéo (de ±0,5 % à ±3 %), à une fréquence choisie. L'identifiant est porté par la fréquence.

## 3. Ce qui a été fait

### Étape 1 : caractérisation du capteur (`charac.mp4`)

Une vidéo de fond gris uniforme, avec une tonalité à 2 Hz d'amplitude décroissante par paliers de 5 s : 10 %, 5 %, 2 %, 1 %, 0,5 %, 0,25 %, précédée d'un palier plat qui sert de référence de bruit. Le fond uniforme évite que le contenu de la vidéo ne fasse varier le signal. Le capteur a été lu en **raw lux** (pas en z-score, qui efface l'amplitude absolue).

Résultats :

| Mesure | Valeur |
|---|---|
| Fréquence d'échantillonnage réelle | ~5,6 Hz (un point toutes les 0,18 s), soit Nyquist ≈ 2,8 Hz |
| Sensibilité | ~1 lux par % de modulation, sur ~195 lux de base |
| Linéarité | oui (10 % → 5 % divise l'amplitude par ~2) |
| Seuil de détection sur 3 s | ~2 % |
| Bruit (palier plat) | ~0,5 lux |

Conséquences :
- **Le principe fonctionne** : le capteur voit la modulation.
- **La fréquence d'échantillonnage impose les fréquences** : tout doit rester bien sous 2,8 Hz. Les 2 Hz et 3 Hz proposés initialement étaient inadaptés, d'où le choix de 0,5 à 1,4 Hz.
- Le bruit baisse en ~1/√T : **intégrer plus longtemps compense la faible amplitude**.

### Étape 2 : de 1 bit à un identifiant (FSK temporelle)

Deux tonalités ne donnent que 1 bit (A ou B). Pour un identifiant, on utilise une **modulation par déplacement de fréquence (M-FSK)** :

- 4 fréquences possibles : **0,5 / 0,8 / 1,1 / 1,4 Hz** ;
- une seule fréquence à la fois, jouée pendant un créneau de **20 s** ;
- chaque créneau porte 2 bits (une fréquence parmi 4) ;
- 4 créneaux, soit **8 bits (0 à 255)**, après 5 s de plat en tête, soit 85 s au total.

Exemple : l'ID 228 s'écrit 11 10 01 00 en binaire, donc les créneaux jouent 1,4 Hz, 1,1 Hz, 0,8 Hz, 0,5 Hz.

## 4. Que font les codes et pourquoi ces choix

### `make_id.py` (génération)

Génère avec ffmpeg un fond gris uniforme (`0xA0A0A0`) dont la luminosité suit `amp·sin(2π·f·t)`, avec f dépendant du symbole du créneau. Le filtre `eq brightness` est **additif**.

| Choix | Raison |
|---|---|
| Fond gris uniforme | Supprime la variation due au contenu, et laisse de la marge avant écrêtage |
| Fréquences 0,5 à 1,4 Hz | Sous Nyquist (2,8 Hz), au moins 4 points par période, pas d'harmonique de l'une sur l'autre |
| Espacement de 0,3 Hz | Largement supérieur à la résolution spectrale d'une fenêtre de 18 s (~0,05 Hz) |
| Créneaux de 20 s | Le seuil mesuré imposait ~20 s d'intégration à 2-3 % |
| CRF 12 | Compression faible, pour que l'encodage ne lisse pas la modulation |
| 5 s de plat en tête | Référence de bruit et repère de début |

### `decode_id.py` (décodage)

Pour chaque créneau, le script garde 1 s de marge de chaque côté et mesure, sur les **timestamps bruts** (sans rééchantillonner), l'amplitude de chacune des 4 fréquences candidates par **moindres carrés** (sinus + cosinus + offset + dérive linéaire). Il retient la fréquence d'amplitude maximale.

| Choix | Raison |
|---|---|
| Moindres carrés sur timestamps bruts | Le capteur est irrégulier (~5,6 Hz), donc éviter l'interpolation qui atténue le signal |
| Offset et dérive retirés | La lumière ambiante dérive lentement |
| Raw lux, pas z-score | Le z-score normalise l'amplitude et peut amplifier du bruit |
| Critère : meilleure amplitude / deuxième meilleure > 2 | Plus honnête qu'un SNR face à un bruit médian estimé sur peu de points |

## 5. Résultats des tests

Plusieurs beacons ont été testés, **jusqu'à une amplitude de 0,005 (0,5 %)**, et l'ID est toujours retrouvé, y compris à 0,5 %.

Exemple à 0,5 % (ID 228 attendu) :

| Symbole | Amplitudes mesurées (0,5 / 0,8 / 1,1 / 1,4 Hz) | Décodé | Rapport au 2e |
|---|---|---|---|
| 0 | 0,37 / 0,27 / 0,06 / **0,74** | 11 | 2,0 |
| 1 | 0,06 / 0,06 / **0,30** / 0,13 | 10 | 2,3 |
| 2 | 0,11 / **0,63** / 0,05 / 0,04 | 01 | 5,6 |
| 3 | **0,21** / 0,08 / 0,02 / 0,14 | 00 | 1,6 |

L'ID décodé (228) est correct. Le décodeur le signale quand même comme « DOUTEUX » parce que le symbole 3 a un rapport de 1,6, sous le seuil de 2 fixé volontairement strict. À 0,5 %, le signal est de l'ordre de 0,5 lux contre un bruit de 0,1 à 0,2 lux, donc la décision correcte est obtenue avec **peu de marge**.

Ce résultat est meilleur que ce que la caractérisation laissait attendre (seuil ~2 % sur 3 s), car les créneaux de 18 s réduisent le bruit en 1/√T. À retenir :
- 0,5 % marche, mais c'est **la limite** : un essai sur plusieurs échecs est possible. Un nombre limité d'essais ne permet pas encore de chiffrer un taux d'erreur.
- En pratique, on travaillera à **2 à 3 fois la limite**, soit environ 1 à 1,5 %.

## 6. Limites actuelles

- **Fond gris uniforme** : cas idéal, pas une vraie vidéo. Le contenu fait varier la luminance moyenne, et `eq brightness` est additif, donc le signal reçu dépend de la scène.
- **Découpe manuelle du CSV** : le début est connu parce que l'enregistrement est coupé à la main. En usage réel, il faut détecter le début automatiquement.
- **Arrondi 8 bits** : à 0,5 % (≈ ±1,3 niveau), `eq` quantifie la modulation sur un gris uniforme, ce qui la déforme un peu.
- **Débit très faible** : 8 bits en 85 s.
- **Pas de contrôle d'erreur** : un créneau faux donne un faux ID.
- **Conditions fixes** : écran à luminosité constante, auto-luminosité désactivée, téléphone à 2-5 cm. La robustesse à la distance et à la lumière ambiante n'est pas testée.

## 7. Prochaines étapes

### A. Tester sur une vraie vidéo (prioritaire)

C'est la validation qui compte pour l'application. Il faut :

1. Passer de `eq brightness` à une **modulation par gain en lumière linéaire avec dithering** (script Python `embed.py` du premier message) : la variation est alors proportionnelle à la luminosité de chaque pixel, et les amplitudes fractionnaires sont correctement rendues.
2. Choisir des vidéos de test variées : scène claire, scène sombre, mouvement rapide, coupes.
3. Mesurer, par scène, l'amplitude reçue (lux par %), le taux d'erreur par symbole et le rapport au 2e. Une **scène sombre** donne moins de lux par % et risque de dégrader le décodage.
4. Comparer A/B à l'œil (vidéo originale contre vidéo avec beacon) pour fixer l'amplitude maximale tolérable.
5. Retester avec la lecture sur un autre appareil et une autre luminosité d'écran.

### B. Rendre le récepteur autonome

Ajouter un **préambule LOCK** (1 Hz, forte amplitude) pour que le récepteur détecte seul le début, et caler les créneaux dessus. Intégrer l'ensemble dans le pipeline (`receivers/`), avec un décodeur à états LOCKING → CALIBRATING → DECODING, en utilisant le flux passthrough pour la calibration.

### C. Passer à l'autre méthode : BPSK sur séquence PN

Si le FSK ne suffit pas (visibilité, scènes sombres, durée), on passe à la **séquence pseudo-aléatoire en BPSK** décrite dans le plan initial :

| | FSK (actuel) | BPSK / PN |
|---|---|---|
| Principe | Une fréquence par symbole | Gain ±1 suivant une séquence PN connue |
| Sensibilité | Bonne | Meilleure (gain de traitement par corrélation) |
| Amplitude nécessaire | ~1 % | Potentiellement < 1 % |
| Synchronisation | Simple | Plus délicate (corrélation, dérive d'horloge) |
| Atout | Simple à valider | Plus de capacité, meilleure discrétion |

La modulation reste la même dans son principe (gain global de la luminosité), seule la forme du signal change. La **caractérisation du capteur reste valable**. En parallèle, on pourra ajouter un code de contrôle (octet de parité ou Hamming) et la répétition de l'ID en boucle avec moyenne des amplitudes, pour qu'un créneau faux soit détecté ou corrigé.

### D. Optimisations ultérieures

Pondération zonale (moduler plus dans les zones claires, mieux masquées), plancher d'amplitude en scène sombre, et augmentation de la fréquence d'échantillonnage côté interface si le capteur le permet (cela multiplie les points intégrés).

## 8. Résumé en trois phrases

Le capteur de luminosité d'un téléphone détecte une modulation sinusoïdale de la luminosité d'une vidéo jusqu'à environ 0,5 % d'amplitude, à condition d'intégrer le signal sur ~20 s. En utilisant 4 fréquences (0,5 à 1,4 Hz) par créneau de 20 s, on encode un ID de 8 bits, retrouvé correctement même à 0,5 %, quoique avec peu de marge. La suite consiste à valider le principe sur de vraies vidéos avec une modulation en lumière linéaire, puis à automatiser la synchronisation et à passer à la méthode BPSK/PN si le FSK atteint ses limites.