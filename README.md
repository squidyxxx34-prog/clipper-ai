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

## À savoir

- Les sons MyInstants ne sont pas vraiment libres de droits (risque de son coupé sur une plateforme).
  Si le téléchargement échoue, des sons synthétisés libres les remplacent.
- Relis chaque clip avant de poster et respecte les briefs de campagne (mention obligatoire,
  sources fournies uniquement, pas de détournement du sens).
- Le MacBook se met en veille capot fermé : laisse-le ouvert et branché pendant les gros lots.
