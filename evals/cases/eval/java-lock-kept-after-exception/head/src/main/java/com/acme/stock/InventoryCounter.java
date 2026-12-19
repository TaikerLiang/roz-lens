package com.acme.stock;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.locks.ReentrantLock;

public class InventoryCounter {

    private final ReentrantLock lock = new ReentrantLock();
    private final Map<String, Integer> counts = new HashMap<>();
    private final List<String> audit = new ArrayList<>();

    public void reserve(String sku, int quantity) {
        lock.lock();
        int available = counts.getOrDefault(sku, 0);
        if (available < quantity) {
            throw new IllegalStateException("Not enough stock for " + sku);
        }
        counts.put(sku, available - quantity);
        audit.add(sku + ":-" + quantity);
        lock.unlock();
    }
}
