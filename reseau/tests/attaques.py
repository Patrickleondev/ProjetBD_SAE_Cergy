"""Tests de robustesse du serveur Voltoise : chaque test joue une attaque et affiche ce que répond le serveur.

    python attaques.py                     liste des tests
    python attaques.py debordement         un test
    python attaques.py tout                tous les tests (environ 1 min 30)
    python attaques.py tout --port 5001    contre un autre serveur

Le serveur doit tourner (lancer_tout.ps1). Les tests n'écrivent dans la base que des charges
de démonstration, comme borne.py : relancer avec -Reinitialiser pour repartir de zéro.
"""
import argparse
import socket
import time

HOTE, PORT = "127.0.0.1", 5000


def connecter(delai=5):
    return socket.create_connection((HOTE, PORT), timeout=delai)


def lire(s, delai=5):
    """Lit une ligne de réponse ; indique aussi si le serveur a fermé ou n'a rien dit."""
    s.settimeout(delai)
    data = b""
    try:
        while not data.endswith(b"\n"):
            morceau = s.recv(4096)
            if not morceau:
                return (data.decode(errors="replace") + " [connexion fermée par le serveur]").strip()
            data += morceau
    except socket.timeout:
        return (data.decode(errors="replace") + " [rien reçu]").strip()
    except OSError:
        return "[connexion coupée par le serveur]"
    return data.decode(errors="replace").strip()


def dire(s, ligne):
    s.sendall(ligne.encode() + b"\n")
    rep = lire(s)
    print("  %-22s -> %s" % (ligne[:22], rep))
    return rep


def titre(t):
    print("\n=== " + t)


def debordement():
    titre("Débordement : 2000 octets sans fin de ligne")
    s = connecter()
    s.sendall(b"A" * 2000)
    print("  réponse :", lire(s))
    print("  ensuite :", lire(s))
    s.close()


def binaire():
    titre("Octets binaires, octet nul, ligne vide")
    s = connecter()
    s.sendall(b"\x00\xff\xfe\x80HELLO\x00\n")
    print("  binaire :", lire(s))
    s.sendall(b"\n")
    print("  ligne vide :", lire(s))
    s.close()


def nombres():
    titre("Nombres hors limites")
    s = connecter()
    dire(s, "HELLO CGY-02-B01")
    for ligne in ["START 99999999999", "START -1", "START 2", "STOP 1E999999999", "STOP 9998", "STOP 12.5", "BYE"]:
        dire(s, ligne)
    s.close()


def flux():
    titre("Trois commandes dans un seul envoi : TCP est un flux, le serveur découpe aux \\n")
    s = connecter()
    s.sendall(b"HELLO CGY-01-B02\nTARIF\nBYE\n")
    time.sleep(0.5)
    print(" ", s.recv(4096).decode().strip().replace("\n", " | "))
    s.close()


def erreurs():
    titre("Cinq erreurs de suite (essayer des numéros de badge, par exemple)")
    s = connecter()
    dire(s, "HELLO CGY-02-B01")
    for badge in (90, 91, 92, 93, 94):
        dire(s, "START %d" % badge)
    print("  ensuite :", lire(s))
    s.close()


def usurpation():
    titre("Deux postes avec le même code de borne")
    a, b = connecter(), connecter()
    print("  poste A :", end=""); dire(a, "HELLO CGY-01-B01")
    print("  poste B :", end=""); dire(b, "HELLO CGY-01-B01")
    dire(a, "BYE")
    a.close(); b.close()


def coupure():
    titre("Coupure brutale en pleine charge (RST, comme un câble arraché)")
    s = connecter()
    dire(s, "HELLO PTS-01-B01")
    dire(s, "START 2")
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
    s.close()
    print("  journal du serveur : « session ... marquee interrompue » ; dans psql :")
    print("  SELECT id_session, statut FROM session_charge ORDER BY id_session DESC LIMIT 1;")


def muette():
    titre("Connexion ouverte qui ne dit rien (30 s)")
    s = connecter(40)
    t0 = time.time()
    print("  réponse :", lire(s, 40), "après %.0f s" % (time.time() - t0))
    s.close()


def goutte():
    titre("Goutte à goutte : HELLO envoyé un octet toutes les 3 s (slowloris)")
    s = connecter(40)
    t0 = time.time()
    try:
        for octet in b"HELLO CGY-01-B01\n":
            s.sendall(bytes([octet]))
            time.sleep(3)
        print("  réponse :", lire(s))
    except OSError:
        print("  coupé après %.0f s : le délai compte depuis la connexion" % (time.time() - t0))
    s.close()


def par_ip():
    titre("Slowloris depuis une seule IP : 30 connexions muettes")
    muettes = [connecter() for _ in range(30)]
    time.sleep(1)
    bilan = {}
    for m in muettes:
        m.setblocking(False)
        try:
            rep = m.recv(200).decode().strip() or "fermée"
        except BlockingIOError:
            rep = "acceptée, en attente de HELLO"
        except OSError:
            rep = "fermée"
        bilan[rep] = bilan.get(rep, 0) + 1
    for rep, n in bilan.items():
        print("  %2d connexions : %s" % (n, rep))
    for m in muettes:
        m.close()


def inondation():
    titre("Inondation : 2000 connexions ouvertes et refermées le plus vite possible")
    t0 = time.time()
    for _ in range(2000):
        socket.create_connection((HOTE, PORT), timeout=2).close()
    print("  2000 connexions en %.1f s" % (time.time() - t0))
    # la borne part de la même IP que l'attaque : tant que le serveur termine les connexions
    # éclair, elle est refusée (ERR 429) comme l'attaquant ; une vraie borne a sa propre IP
    t0 = time.time()
    while True:
        s = connecter(10)
        s.sendall(b"HELLO CGY-01-B01\n")
        rep = lire(s)
        if rep.startswith("OK") or time.time() - t0 > 20:
            break
        print("  depuis la même IP : %s (à %.1f s)" % (rep, time.time() - t0))
        s.close()
        time.sleep(0.5)
    print("  vraie borne : %s, à %.1f s" % (rep, time.time() - t0))
    if rep.startswith("OK"):
        dire(s, "BYE")
    s.close()


TESTS = {
    "debordement": debordement, "binaire": binaire, "nombres": nombres, "flux": flux,
    "erreurs": erreurs, "usurpation": usurpation, "coupure": coupure, "muette": muette,
    "goutte": goutte, "par_ip": par_ip, "inondation": inondation,
}


def main():
    global HOTE, PORT
    p = argparse.ArgumentParser(description="tests de robustesse du serveur Voltoise")
    p.add_argument("test", nargs="?", help="nom du test, ou « tout »")
    p.add_argument("--hote", default=HOTE)
    p.add_argument("--port", type=int, default=PORT)
    args = p.parse_args()
    HOTE, PORT = args.hote, args.port
    if args.test == "tout":
        for f in TESTS.values():
            f()
    elif args.test in TESTS:
        TESTS[args.test]()
    else:
        print("tests :", ", ".join(TESTS), "ou tout")


if __name__ == "__main__":
    main()
