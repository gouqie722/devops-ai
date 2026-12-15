package example;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;

/** Minimal JDK-only HTTP service with a /health endpoint. */
public final class App {
    private App() {}

    public static HttpServer createServer(String host, int port) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress(host, port), 0);
        server.createContext("/health", exchange ->
                send(exchange, 200, "application/json", "{\"status\":\"ok\"}"));
        server.createContext("/", exchange -> {
            if ("/".equals(exchange.getRequestURI().getPath())) {
                send(exchange, 200, "text/plain; charset=utf-8", "DevOps AI Java example\n");
            } else {
                send(exchange, 404, "text/plain; charset=utf-8", "not found\n");
            }
        });
        return server;
    }

    private static void send(HttpExchange exchange, int status, String type, String body)
            throws IOException {
        byte[] data = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", type);
        exchange.sendResponseHeaders(status, data.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(data);
        }
    }

    public static void main(String[] args) throws IOException {
        String host = System.getenv().getOrDefault("HOST", "127.0.0.1");
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));
        HttpServer server = createServer(host, port);
        server.start();
        System.out.println("Listening on http://" + host + ":" + port);
    }
}
