package com.acme.catalog;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.Locale;
import org.junit.jupiter.api.Test;

class PriceFormatterTest {

    @Test
    void formatsAmount() {
        assertThat(PriceFormatter.format(new BigDecimal("12.50"), Locale.US)).isEqualTo("$12.50");
    }

    @Test
    void showsDashForMissingAmount() {
        assertThat(PriceFormatter.format(null, Locale.US)).isEqualTo("-");
    }
}
