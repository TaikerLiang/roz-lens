package com.acme.catalog;

import java.math.BigDecimal;
import java.text.NumberFormat;
import java.util.Locale;

public final class PriceFormatter {

    private PriceFormatter() {
    }

    public static String format(BigDecimal amount, Locale locale) {
        return NumberFormat.getCurrencyInstance(locale).format(amount);
    }
}
