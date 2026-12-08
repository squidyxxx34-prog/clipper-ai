# Clipper AI — Clip Factory (Mac)

Ton Mac transforme tes vidéos en shorts viraux prêts à poster, tout seul, en tâche de fond.
Style de montage = ton house style validé (cold open, rewind VHS, punch-ins, shake, SFX meme,
sous-titres Montserrat mot par mot, emojis iPhone, -14 LUFS). Pour : chaîne Rob Run, Leonida Clipz,
campagnes Content Rewards / Whop.

## Installation (une fois, ~10 min)

Ouvre **Terminal** et colle :

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" && git clone https://github.com/squidyxxx34-prog/clipper-ai ~/cash-machine && bash ~/cash-machine/install.sh
```

Il te demandera ton mot de passe Mac (pour Homebrew).
À la fin, tape `claude` une fois et connecte-toi avec ton compte Claude Pro (c'est lui qui choisit
les moments et écrit les titres, sans API payante).

## Utilisation

| Tu fais | Il se passe |
|---|---|
| Glisser une vidéo dans `~/Movies/ClipFactory/inbox` | clips plein écran 9:16 qui suivent les visages |
| Glisser une session de jeu dans `inbox/gameplay` | jeu entier sur fond flou, titre en haut, sous-titres en bas |
| Glisser une vidéo horizontale dans `inbox/split` | **split-screen** : l'histoire en haut, contenu satisfaisant en bas, sous-titres sur la jointure |
| Coller des liens dans `inbox/liens.txt` (option : `1:02:30-1:09:00` après le lien) | téléchargement + clips |
| `clip https://youtube.com/watch?v=...` | pareil, tout de suite |

Les clips arrivent dans `~/Movies/ClipFactory/a-poster/` avec un `.txt` (légende + hashtags + note
de Claude) et une notification. La source part dans `traites/`.

Autres commandes : `clip status`, `clip ouvrir`, `clip logs`, `clip stop` / `clip start`,
`clip awake` (Mac éveillé tant qu'il est branché), `clip maj`.

Réglages : `~/Movies/ClipFactory/config.json` (nombre de clips, durée, langue des titres, hashtags…).

## Comment ça marche

1. Transcription locale avec horodatage des mots (faster-whisper).
2. Moments candidats = pics d'énergie audio au-dessus du niveau local + mots « hype » + débit.
3. Claude Code (`claude -p`) note les candidats comme un scrolleur fatigué, garde les meilleurs,
   écrit le titre (2 lignes), les mots à mettre en vert, l'emoji et la légende. Sans Claude : choix
   automatique + titres de secours.
4. Détection de visages (YuNet) → recadrage qui suit la personne, ou mise en page gameplay.
5. Rendu `clipfactory/viral_edit.py` (moteur du skill viral-clip-edit, édition Mac).

## Split-screen « histoire + satisfaisant »

Le format qui captive : en haut une anecdote / un hot take / une interview (recadré plein cadre sur le visage),
en bas une scène satisfaisante **générée en code** (`clipfactory/satisfying.py`) — donc 100 % originale, zéro
reupload, aucun risque de « contenu non original » ni de son coupé :

- `sable` : bloc de sable cinétique multicolore tranché au couteau, les tranches basculent et s'empilent (son ASMR crunchy)
- `squishy` : gelée kawaii écrasée par une presse hydraulique, elle éclate toutes les 4 pressions (squelch, pop, boing)
- `balle` : balle qui rebondit en musique dans des anneaux néon et s'en échappe un par un (notes, verre brisé)

Claude choisit les moments « histoire » (setup → chute compréhensible sans contexte), écrit le titre-question,
les silences sont coupés (jump cuts), mots clés en vert, emoji + boom + punch-in sur la chute, -14 LUFS, 60 fps.
Réglages dans `config.json` : `duree_split` (20–45 s), `scene_split` (`auto` = alterne celles de `scenes_split`), `fps_split`,
`split_bas_masque` (ex. `0.2` pour sortir du cadre des sous-titres incrustés en bas de la source).

À la main : `clip video.mp4 --split`, ou une spec JSON (exemple dans `examples/split_spacex.json`) :

```bash
.venv/bin/python clipfactory/split_edit.py render examples/split_spacex.json          # 1080x1920
.venv/bin/python clipfactory/split_edit.py render examples/split_spacex.json --4k60   # 2160x3840 @ 60 fps
.venv/bin/python clipfactory/satisfying.py preview sable apercu.mp4 10                # tester une scène
```

## Publication auto TikTok + YouTube Shorts (Buffer)

Une seule fois : `clip connecter` (lancé tout seul par `clip maj` si Buffer n'est pas encore connecté).
Buffer s'ouvre, tu te connectes comme d'habitude, « + New Key » → « Copy » : la clé est récupérée toute seule,
puis il vérifie que TikTok et YouTube sont connectés dans Buffer (sinon il ouvre la page et attend).

Ensuite chaque clip noté ≥ `note_min` (6/10 par Claude) part dans la file : la vidéo est envoyée directement à
Buffer (pas besoin de Drive), puis programmée sur TikTok + YouTube Shorts aux créneaux de ton planning Buffer
(titre YouTube = le titre du clip, légende = celle écrite par Claude). Plan gratuit = 10 posts programmés : si la
file Buffer est pleine, les clips attendent dans `a-poster/.publication.json` et partent tout seuls quand une
place se libère. Notif à chaque programmation. Une fois le clip réellement publié partout, son .mp4 et son
.txt partent à la Corbeille (`supprimer_apres_publication`, `false` pour les garder ; gardés aussi en cas d'erreur).

Réglages (`config.json` → `publication`) : `mode` (`file` = créneaux Buffer, `direct` = tout de suite, `brouillon`
= brouillons à valider dans l'appli Buffer), `note_min`, `legende_extra` (ex. `@fomo` exigé par une campagne),
`chaines` (`auto` ou liste d'ids), `youtube_categorie`. Commandes : `clip chaines`, `clip poster CLIP.mp4`,
`clip publication on|off|file`.

## À savoir

- Les sons MyInstants ne sont pas vraiment libres de droits (risque de son coupé sur une plateforme).
  Si le téléchargement échoue, des sons synthétisés libres les remplacent.
- Relis chaque clip avant de poster et respecte les briefs de campagne (mention obligatoire,
  sources fournies uniquement, pas de détournement du sens).
- Le MacBook se met en veille capot fermé : laisse-le ouvert et branché pendant les gros lots.
