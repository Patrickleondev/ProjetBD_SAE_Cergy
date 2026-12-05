package fr.voltoise.serveur;

import java.io.FileInputStream;
import java.io.IOException;
import java.net.BindException;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.Properties;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Semaphore;
import java.util.concurrent.atomic.AtomicInteger;

public class ServeurBornes {

    // nombre de dialogues en meme temps ; au-dela, la connexion est refusee tout de suite
    // (avant : elle attendait dans une file sans limite, et une inondation de connexions
    // faisait attendre les vraies bornes)
    private static final int MAX_BORNES = 50;

    private static final AtomicInteger compteurDialogues = new AtomicInteger(1000);
    private static final DateTimeFormatter HEURE = DateTimeFormatter.ofPattern("HH:mm:ss");

    // une place par dialogue en cours, rendue a la fin du dialogue
    private static final Semaphore places = new Semaphore(MAX_BORNES);
    // nombre de connexions ouvertes par adresse IP
    private static final ConcurrentHashMap<String, AtomicInteger> parIp = new ConcurrentHashMap<>();

    public static void main(String[] args) throws IOException {
        Properties config = new Properties();
        String fichier = args.length > 0 ? args[0] : "serveur.properties";
        try (FileInputStream in = new FileInputStream(fichier)) {
            config.load(in);
        }

        int port = Integer.parseInt(config.getProperty("port", "5000"));
        // une vraie borne a sa propre adresse : beaucoup de connexions depuis une seule IP,
        // c'est un poste qui essaie de prendre toutes les places
        int maxParIp = Integer.parseInt(config.getProperty("max.par.ip", "10"));
        AccesBase.configurer(config.getProperty("db.url"),
                config.getProperty("db.user"),
                config.getProperty("db.password"));

        ExecutorService pool = Executors.newFixedThreadPool(MAX_BORNES);

        try (ServerSocket serveur = new ServerSocket(port)) {
            log("serveur en ecoute sur le port " + port + " (" + MAX_BORNES + " bornes, "
                    + maxParIp + " connexions par IP)");
            while (true) {
                Socket socket = serveur.accept();
                String ip = socket.getInetAddress().getHostAddress();
                AtomicInteger deCetteIp = parIp.computeIfAbsent(ip, k -> new AtomicInteger());
                if (deCetteIp.incrementAndGet() > maxParIp) {
                    deCetteIp.decrementAndGet();
                    refuser(socket, "ERR 429 trop de connexions depuis " + ip);
                    continue;
                }
                if (!places.tryAcquire()) {
                    deCetteIp.decrementAndGet();
                    refuser(socket, "ERR 503 serveur plein");
                    continue;
                }
                DialogueBorne dialogue = new DialogueBorne(socket, compteurDialogues.incrementAndGet());
                pool.submit(() -> {
                    try {
                        dialogue.run();
                    } finally {
                        deCetteIp.decrementAndGet();
                        places.release();
                    }
                });
            }
        } catch (BindException e) {
            // un autre programme (souvent un serveur deja lance) occupe le port
            log("port " + port + " deja utilise : arreter l'autre serveur ou changer port= dans " + fichier);
            System.exit(1);
        }
    }

    // Repond une ligne et ferme, sans prendre de thread ni de connexion a la base.
    private static void refuser(Socket socket, String message) {
        try (socket) {
            socket.getOutputStream().write((message + "\n").getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            // le client est deja parti : rien a faire
        }
        log("refus " + socket.getInetAddress().getHostAddress() + " : " + message);
    }

    static synchronized void log(String message) {
        System.out.println("[" + LocalTime.now().format(HEURE) + "] " + message);
    }
}
