package com.acme.orders;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import java.time.Instant;

@Entity
public class Order {

    @Id
    private Long id;

    @Column(nullable = false)
    private Instant createdAt;

    protected Order() {
    }
}
