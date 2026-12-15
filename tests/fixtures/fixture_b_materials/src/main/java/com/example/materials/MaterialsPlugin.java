package com.example.materials;

import org.bukkit.Material;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.inventory.ItemStack;
import org.bukkit.plugin.java.JavaPlugin;

public class MaterialsPlugin extends JavaPlugin {

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (!(sender instanceof Player)) {
            return false;
        }
        Player player = (Player) sender;
        if (command.getName().equalsIgnoreCase("givewool")) {
            ItemStack wool = new ItemStack(Material.WOOL, 1, (short) 14);
            ItemStack dye = new ItemStack(Material.INK_SACK, 1, (short) 1);
            player.getInventory().addItem(wool);
            player.getInventory().addItem(dye);
            player.sendMessage("Gave wool and dye");
            return true;
        }
        return false;
    }
}
