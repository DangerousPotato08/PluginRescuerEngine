package com.example.internals;

// PluginsRescuer flag: server-internals-flag: net.minecraft.server and versioned internal packages are unsupported on Paper 26.1.2; needs a person
import net.minecraft.server.v1_12_R1.MinecraftServer;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.plugin.java.JavaPlugin;

public class InternalsPlugin extends JavaPlugin {

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (command.getName().equalsIgnoreCase("vercheck")) {
            String version = Bukkit.getServer().getClass().getPackage().getName().split("\\.")[3];
            String nms = MinecraftServer.class.getName();
            sender.sendMessage("Version: " + version + " NMS: " + nms);
            return true;
        }
        return false;
    }
}
