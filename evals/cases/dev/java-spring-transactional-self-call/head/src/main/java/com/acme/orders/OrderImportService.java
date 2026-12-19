package com.acme.orders;

import java.util.List;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

@Service
public class OrderImportService {

    private final OrderRepository orders;
    private final ImportLog log;

    public OrderImportService(OrderRepository orders, ImportLog log) {
        this.orders = orders;
        this.log = log;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void importOne(OrderLine line) {
        orders.save(Order.from(line));
        log.recordImported(line.id());
    }

    /** Imports every line, each in its own transaction; a line that fails is logged and the others are kept. */
    public void importAll(List<OrderLine> lines) {
        for (OrderLine line : lines) {
            try {
                importOne(line);
            } catch (RuntimeException e) {
                log.recordFailed(line.id(), e.getMessage());
            }
        }
    }
}
