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
}
