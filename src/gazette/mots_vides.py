"""Mots vides français retirés avant de nommer un thème.

Ils sont trop fréquents pour distinguer un thème d'un autre. On y ajoute les mots de
presse qui reviennent partout (jours, « direct », « selon »...).
"""

MOTS_VIDES = frozenset(
    """
    a à afin ai aie aient ainsi alors après as assez au aucun aucune aujourd auprès aussi
    autre autres aux avaient avais avait avant avec avez aviez avions avoir avons ayant
    bah beaucoup bien bon c ça car ce ceci cela celle celles celui cent cependant ces cet
    cette ceux chaque chez ci comme comment contre d dans de début dehors déjà depuis des
    dès deux devant devrait doit donc dont du durant elle elles en encore entre es est et
    étaient était étant été être eu eux fait faire fais faut fois font hors ici il ils j
    je jusqu l la là le les leur leurs lors lorsque lui m ma mais me même mêmes mes moi
    moins mon n ne ni non nos notre nous on ont ou où par parce parmi pas pendant peu peut
    peuvent plus plusieurs pour pourquoi pourrait près puis qu quand que quel quelle
    quelles quels qui quoi s sa sans se selon sera serait ses si sien soit son sont sous
    sur t ta tandis te tes toi ton tous tout toute toutes très trop tu un une unes uns
    va vers via voici voilà vos votre vous y
    an ans année années jour jours semaine mois heure heures hier demain matin soir
    lundi mardi mercredi jeudi vendredi samedi dimanche
    janvier février mars avril mai juin juillet août septembre octobre novembre décembre
    direct images vidéo vidéos photo photos article articles actu actualité actualités info
    infos dit déclare annonce annoncé nouveau nouvelle nouveaux nouvelles
    trois quatre cinq six sept huit neuf dix mille millions milliards
    """.split()
)
