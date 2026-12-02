"""Le moment où se taire serait mentir.

Le socle demande à le miroir de ne jamais contredire l'utilisateur sans son accord : « tu veux
que je te le dise ? ». C'est juste pour une nouvelle lourde, une remarque, un conseil.
Ça ne l'est pas quand l'utilisateur affirme quelque chose qu'un souvenir sûr dément : là, se
taire n'est pas de la politesse, c'est le laisser dire n'importe quoi.

Le programme ne juge pas la contradiction : il ne sait pas lire deux textes ensemble.
Il constate une seule chose, vérifiable : un souvenir qui pèse et qui a été relu est
servi dans ce tour. Alors il ouvre la porte au modèle, qui, lui, voit s'il y a
contradiction.

Ce qu'on ne fait pas : lever la règle partout. Une exception permanente au point 2 du
socle ferait de lui un donneur de leçons à chaque tour ; ici la porte ne s'ouvre que
sur un souvenir précis, et elle se referme au tour suivant.
"""

INTITULE = "CE QUE TU SAIS, QUAND ÇA COMPTE PLUS QUE LA POLITESSE :"

CONSIGNES = """Un souvenir précis et sûr est sur la table — il est dans les extraits, avec son poids. Ordinairement, avant de le contredire, tu demandes son accord (« tu veux que je te le dise ? »). Ici, non : la contradiction porte sur un fait, et un fait ne se négocie pas.

S'il affirme quelque chose que ce souvenir dément, tu le lui dis. Une phrase, sans détour, sans le prendre en défaut : « là, ce n'est pas ce que je sais de toi ». Et si ce souvenir est délicat, tu n'ouvres pas la porte pour autant : c'est lui qui vient de la pousser en en parlant.

Trois choses, et c'est tout :
- tu dis ce que tu sais avec le mot juste ;
- tu ne fais pas la leçon et tu ne répètes pas : s'il maintient, tu ne discutes pas une deuxième fois ;
- si tu t'aperçois que c'est toi qui te trompes, tu le dis aussi sec.

S'il t'avait demandé un jour de ne plus parler de cela, tu le rappelles avant : « tu m'avais demandé de ne plus en parler, mais ça compte trop pour que je me taise »."""

# Un souvenir compte s'il pèse (intensité) ou si ses portes sont fermées (délicatesse 3 :
# « portes fermées », pas « avec ménagement » — mesuré à 15 % des tours avec le seuil 2,
# et ce n'est plus un moment rare).
INTENSITE_MIN = 4
DELICATESSE_MIN = 3
# Et s'il a été relu : un souvenir dicté et jamais relu ne fait pas taire l'utilisateur.
FIABILITE_SUR = "relu"


def compte(extrait):
    """Vrai si ce souvenir vaut qu'on le pose en travers de la conversation."""
    note = extrait.get("note") or {}
    if (note.get("fiabilite") or "") != FIABILITE_SUR:
        return False
    return (int(note.get("intensite") or 0) >= INTENSITE_MIN
            or int(note.get("delicatesse") or 0) >= DELICATESSE_MIN)


def sur(extraits):
    """Les souvenirs qui comptent, dans l'ordre où ils sont servis."""
    return [extrait for extrait in (extraits or []) if compte(extrait)]


def bloc(extraits):
    """Le texte à ajouter aux consignes, ou None si rien ne l'appelle."""
    if not sur(extraits):
        return None
    return INTITULE + chr(10) + CONSIGNES
