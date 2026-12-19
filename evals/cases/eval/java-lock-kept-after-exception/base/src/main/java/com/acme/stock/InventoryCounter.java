package com.acme.stock;

import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.locks.ReentrantLock;

public class InventoryCounter {

    private final ReentrantLock lock = new ReentrantLock();
    private final Map<String, Integer> counts = new HashMap<>();

    public void reserve(String sku, int quantity) {
        lock.lock();
        try {
            int available = counts.getOrDefault(sku, 0);
            if (available < quantity) {
                throw new IllegalStateException("Not enough stock for " + sku);
            }
            counts.put(sku, available - quantity);
        } finally {
            lock.unlock();
        }
    }
}
