# Mnemoptra

**Le miroir de ta mémoire. Une autre façon de te rencontrer.**

Mnemoptra est un logiciel de conversation qui garde la mémoire de ce que tu lui confies —
dans un dossier de fichiers que tu peux ouvrir, lire et corriger. Il ne répond qu'à partir
de ce qu'il y trouve, et il dit quand il ne sait pas.

Ce n'est pas un assistant de plus : c'est une mémoire avec laquelle tu peux dialoguer.

> **État : première version du programme.** Le code est dans `app/` et tourne ; il n'y a
> encore ni installeur ni paquet publié : on le lance depuis les sources (voir plus bas).

## Un nom forgé sur *mnémé*

Mnemoptra est un nom inventé, construit sur *mnémé*, la mémoire en grec. Ce n'est pas un mot
grec ancien ni une traduction : c'est une création. Le miroir, lui, n'est pas dans
l'étymologie mais dans la promesse — un miroir qui ne renvoie pas seulement ton image du
moment, mais les traces de ton histoire.

## Ce que ça fait

**Ta mémoire est un dossier de fichiers.** Pas une base de données, pas un modèle entraîné :
des fichiers Markdown — des fiches, des faits datés, des souvenirs, des notes. Tu les ouvres
avec n'importe quel éditeur de texte, tu corriges une phrase, tu supprimes une ligne ;
l'application lit ce qui est écrit, rien d'autre.

**Chaque note porte son poids.** Une note n'est pas qu'un texte : elle a une valence
(agréable, désagréable, neutre), une intensité, une **délicatesse** (de 1 à 3 — tout ne se
dit pas de la même façon), les personnes concernées, un thème, la date de l'événement, un
statut et un degré de fiabilité. C'est ce qui évite de traiter un souvenir ancien comme un
fait d'aujourd'hui.

**Il cherche dans tes mots.** La recherche est locale : elle classe les passages par mots et
par sens, sans réseau et sans service extérieur.

**Il répond avec ses sources, et il s'abstient.** Une réponse s'appuie sur des extraits,
cités. Si la mémoire ne contient rien, il le dit au lieu d'inventer. Si deux souvenirs se
contredisent, il le signale au lieu de choisir en silence.

**L'atelier de la nuit.** Après une conversation, un travail de fond range ce qui a été dit :
un résumé, les faits nouveaux, les règles qui se dessinent, les traits qui se précisent. Le
lendemain, la mémoire est plus dense, et tu peux voir ce qui a été ajouté.

**La voix, en option.** Dictée locale, parole locale, et l'on peut couper la parole à
l'assistant en cours de phrase. Tout l'audio peut rester éteint : Mnemoptra fonctionne très
bien à l'écrit.

**Ton modèle, ta clé.** Cinq routes sont prévues : un modèle local (Qwen 8B via Ollama), ou
un service (DeepSeek, Ollama Cloud, Xiaomi MiMo). Tu mets ta clé dans les réglages. La
recherche, la mémoire et la voix ne dépendent d'aucun service.

**Chez toi.** Le programme tourne sur ta machine (`127.0.0.1`), sans compte, sans
télémétrie ; rien ne part ailleurs, sauf ce que tu envoies au modèle que tu as choisi.

## Un miroir, pas un perroquet

Un miroir utile ne flatte pas. Quand ta mémoire contient deux choses qui ne s'accordent pas —
un projet qui compte et des mois sans y toucher, une image de toi et des faits qui la
contredisent — Mnemoptra peut le montrer. Relever un décalage n'est pas juger : c'est remettre
à ta disposition ce que tu as confié, pour que tu en fasses quelque chose.

C'est aussi pour cela qu'il a le droit de dire « je ne sais pas » et « peut-être que je me
trompe ».

## Ton double, sans être ton clone

Un clone répéterait tes habitudes et tes angles morts. Mnemoptra est un double de dialogue :
assez proche de ton histoire pour comprendre tes références, assez distinct pour te proposer
un autre regard.

Il remet en conversation celui que tu étais (les souvenirs confiés), celui que tu es (tes
préoccupations du moment) et celui que tu veux devenir (tes valeurs, tes projets). Son rôle
n'est pas de révéler un « vrai toi » caché, mais de t'aider à explorer tes facettes sans te
réduire à une seule.

## T'aider à évoluer, à tes propres repères

Pas devenir plus performant, ni ressembler à un modèle imposé. Plutôt : mieux comprendre tes
réactions, reconnaître ce qui compte pour toi au-delà des attentes des autres, repérer une
répétition sans la croire fatale, et reconnaître tes progrès même quand ton regard sur toi
reste sévère.

## Ce qu'il ne fait pas

- **Il ne fait pas de thérapie** et ne pose aucun diagnostic. Il n'est pas un professionnel et
  ne remplace personne.
- **Il ne connaît pas ta vie** : seulement ce que tu lui as confié, et il le dit.
- **Le parcours d'apprentissage guidé est en construction** : aujourd'hui on remplit la
  mémoire en important un historique ou en parlant ; l'entretien question par question
  arrive.
- **Pas de chiffrement au repos** : les fichiers sont en clair sur ton disque, protégés par
  ton compte et tes sauvegardes.
- **Pas d'application mobile**, pas de version hébergée.

## Tu restes l'auteur de ton histoire

Des règles de conception, tenues dans le code quand c'est possible :

- tu peux consulter, corriger et supprimer ce qu'il retient ;
- il distingue ce que tu as raconté de ce qu'il suppose (c'est le rôle du degré de fiabilité) ;
- il peut dire « je ne sais pas » ;
- il ne transforme pas un souvenir en vérité définitive sur ta personnalité ;
- il ne prétend pas connaître les souvenirs que tu ne lui as jamais confiés.

*À venir : choisir, à chaque échange, d'être simplement écouté ou d'être davantage questionné.*

## Plusieurs profils, plusieurs mémoires

Mnemoptra peut porter plusieurs personnes sur la même machine. Un **profil** a un prénom, un
genre, une voix, un prompt système et une **mémoire** — et deux profils peuvent désigner la
même mémoire : on change alors de rôle et de voix en gardant les faits.

- la page d'ouverture liste les profils ; un profil peut demander son mot de passe ;
- l'administration (`/admin`) édite le profil ouvert, sa voix et son prompt ;
- un profil **superadmin** voit les autres profils, les crée, les ouvre sans leur mot de passe
  et lève leur verrou ;
- les prompts système peuvent être partagés : la banque garde des textes nommés, et corriger
  « Amerigolo » corrige tous les profils qui le désignent ;
- au premier démarrage, un profil de départ est créé et reprend la mémoire déjà là — aucun
  fichier n'est déplacé ; devant une mémoire qui vit déjà dans le dossier du programme (une
  instance privée, par exemple), il ne crée rien et le dit, plutôt que de basculer la racine ;
- **dix rôles de compagnons** sont livrés — le confident, l'archiviste, la grande sœur, le vieux
  sage, la muse, le coach, l'ami taquin, la gardienne, l'explorateur, le poète. Ils entrent dans
  la banque au premier démarrage : on choisit un rôle, on lui donne un prénom, et c'est un
  compagnon. Une copie retouchée n'est jamais écrasée ;
- devant chaque voix, un bouton **Écouter** fait entendre un échantillon — la voix se choisit à
  l'oreille, pas sur un nom.

La mémoire d'un profil **ne peut pas vivre dans le dossier du programme** : elle est à la
personne, donc ailleurs — ce qui est dans le dépôt part chez tout le monde au prochain envoi. Le
programme le refuse et le dit.

Le mot de passe **ne chiffre rien** : c'est un verrou de porte, pas une serrure, et les dossiers
restent lisibles sur le disque. S'il est oublié, la sortie de secours est une commande :

```bash
python3 app/motdepasse.py                     # la liste des profils, et qui a un verrou
python3 app/motdepasse.py --effacer <profil>  # retirer le verrou d'un profil
```

Une seule session à la fois : changer de profil relance le serveur en place, et deux
navigateurs ouverts ensemble voient le même profil.

## Comment ça commence

La mémoire démarre **vide**. Rien n'est pré-rempli, aucun exemple, aucune vie inventée : la
première fois, Mnemoptra ne sait rien de toi, et il te le dit. C'est normal, et c'est le
principe.

## Lancer depuis les sources

Il faut Python 3.10 ou plus récent, et rien d'autre : le serveur n'utilise que la bibliothèque
standard, sans dépendance à installer.

```bash
python3 app/serveur.py     # ouvre http://127.0.0.1:8812 — la page de connexion d'abord
python3 app/verifier.py    # la suite de contrôles : 473 contrôles, 0 échec (mesuré le 03/12/2026)
```

La première fois, la mémoire est vide : les pages s'ouvrent, il n'y a rien à chercher, et c'est
le point de départ prévu. La voix et la dictée demandent des outils à part ; l'écrit fonctionne
sans eux. Sous Windows, un lanceur et un paquet sans installation sont prévus au lot suivant.

## Où vivent tes données

Dans un dossier chez toi (`~/.local/share/mnemoptra`, et `Documents\Mnemoptra` sous
Windows). Tu peux le sauvegarder en copiant le dossier, le déplacer, ou le lire hors de
l'application. Rien ne part ailleurs sans que tu l'aies décidé.

## Licence

**MIT** — tu peux l'utiliser, le modifier, le redistribuer, y compris commercialement, à
condition de citer l'origine. Voir [LICENSE](LICENSE).

---

*Mnemoptra. Te retrouver. Te questionner. Devenir.*
