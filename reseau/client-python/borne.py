"""Client réseau : simule une borne de recharge Voltoise.

    python borne.py CGY-01-B01                  charge complète automatique
    python borne.py CGY-01-B01 --badge 4        même chose avec un badge bloqué
    python borne.py CGY-01-B01 -i               mode interactif, on tape les commandes
"""
import argparse
import random
import re
import socket
import sys
import time

TAILLE_MAX_LIGNE = 1024


class ErreurProtocole(Exception):
    """Le serveur a répondu quelque chose qui ne respecte pas le protocole."""


def champs(reste, motif):
    """Découpe une réponse OK selon son format ; refuse une réponse mal formée."""
    m = re.fullmatch(motif, reste)
    if not m:
        raise ErreurProtocole("réponse inattendue du serveur : " + reste[:80])
    return m.groups()


class Borne:
    def __init__(self, hote, port, code, delai=10):
        self.code = code
        self.sock = socket.create_connection((hote, port), timeout=delai)
        # makefile lit ligne par ligne : TCP ne garde pas les frontières de messages ;
        # errors="replace" : un octet qui n'est pas de l'UTF-8 ne fait pas planter la borne
        self.flux = self.sock.makefile("r", encoding="utf-8", errors="replace", newline="\n")

    def envoyer(self, message):
        """Envoie une ligne et renvoie (ok, reste de la réponse)."""
        print("->", message)
        self.sock.sendall((message + "\n").encode("utf-8"))
        reponse = self.flux.readline(TAILLE_MAX_LIGNE)
        if not reponse:
            raise ConnectionError("le serveur a fermé la connexion")
        if not reponse.endswith("\n"):
            # 1024 caractères sans fin de ligne : ce n'est pas notre serveur, on n'en lit pas plus
            raise ErreurProtocole("réponse de plus de %d caractères" % TAILLE_MAX_LIGNE)
        # netcat sous Windows termine ses lignes par \r\n
        reponse = reponse.rstrip("\r\n")
        print("<-", reponse)
        statut, _, reste = reponse.partition(" ")
        return statut == "OK", reste

    def fermer(self):
        self.flux.close()
        self.sock.close()


def charge_complete(borne, id_badge):
    ok, reponse = borne.envoyer("HELLO " + borne.code)
    if not ok:
        print("borne refusée par le serveur, arrêt")
        return

    _, etat = champs(reponse, r"(\d+) ([a-z_]+)")
    if etat != "libre":
        print("la borne est en état", etat, ": pas de charge possible")
        borne.envoyer("BYE")
        return

    borne.envoyer("TARIF")

    ok, reponse = borne.envoyer("START %d" % id_badge)
    if not ok:
        # badge refusé : la borne affiche l'erreur et ne délivre pas de courant
        print("charge refusée :", reponse)
        borne.envoyer("BYE")
        return

    print("charge en cours...")
    time.sleep(2)
    energie = round(random.uniform(5, 40), 3)

    borne.envoyer("TARIF")
    ok, reponse = borne.envoyer("STOP %s" % energie)
    if ok:
        id_session, montant, mode = champs(reponse, r"(\d+) (\d+\.\d{2}) (CB|FACTURE)")
        print("session %s terminée, %s kWh, %s euros" % (id_session, energie, montant))
        if mode == "CB":
            # particulier : le terminal de paiement de la borne encaisse, puis on prévient le serveur
            print("paiement par carte bancaire de %s euros..." % montant)
            time.sleep(1)
            reference = "CB-%08d" % random.randint(0, 99999999)
            print("paiement accepté, transaction", reference)
            borne.envoyer("PAYE %s %s" % (id_session, reference))
        else:
            # entreprise : rien à payer à la borne, la charge ira sur la facture du mois
            print("client entreprise : charge ajoutée à la facture mensuelle")

    borne.envoyer("BYE")


# Format de chaque commande, le même que celui que le serveur vérifie.
# Une commande hors protocole n'est pas envoyée : pour tester le serveur avec des erreurs, on passe par netcat.
FORMATS = {
    "HELLO": (r"[A-Z]{3}-\d{2}-B\d{2}", "HELLO <code_borne>, ex. HELLO CGY-01-B01"),
    "TARIF": (None, "TARIF"),
    "START": (r"\d{1,9}", "START <id_badge>, un entier"),
    "STOP": (r"\d{1,3}(\.\d{1,3})?", "STOP <energie_kwh>, de 0 à 300, ex. STOP 12.5"),
    "PAYE": (r"\d{1,9} CB-[0-9A-Z-]{4,16}", "PAYE <id_session> CB-<reference>"),
    "STATUS": (r"libre|hors_service|maintenance", "STATUS libre|hors_service|maintenance"),
    "BYE": (None, "BYE"),
}


def verifier(ligne):
    """Renvoie None si la commande respecte le protocole, sinon le format attendu."""
    commande, _, reste = ligne.partition(" ")
    if commande not in FORMATS:
        return "commande inconnue : " + ", ".join(FORMATS)
    motif, usage = FORMATS[commande]
    if motif is None:
        return None if not reste else usage
    if not re.fullmatch(motif, reste):
        return usage
    if commande == "STOP" and float(reste) > 300:
        return usage
    return None


def interactif(borne):
    print("commandes : HELLO, START, STOP, PAYE, TARIF, STATUS, BYE (ligne vide pour quitter)")
    while True:
        ligne = " ".join(input("> ").split())
        if not ligne:
            break
        erreur = verifier(ligne)
        if erreur:
            print("non envoyé :", erreur)
            continue
        borne.envoyer(ligne)
        if ligne == "BYE":
            break


def main():
    p = argparse.ArgumentParser(description="borne de recharge simulée")
    p.add_argument("code", help="code de la borne, ex. CGY-01-B01")
    p.add_argument("--hote", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--badge", type=int, default=1)
    p.add_argument("-i", "--interactif", action="store_true")
    args = p.parse_args()

    try:
        borne = Borne(args.hote, args.port, args.code)
    except OSError as e:
        print("connexion impossible à %s:%d : %s" % (args.hote, args.port, e))
        sys.exit(1)

    try:
        if args.interactif:
            interactif(borne)
        else:
            charge_complete(borne, args.badge)
    except (ConnectionError, socket.timeout) as e:
        print("connexion perdue :", e)
        sys.exit(2)
    except ErreurProtocole as e:
        print("arrêt :", e)
        sys.exit(3)
    finally:
        borne.fermer()


if __name__ == "__main__":
    main()
