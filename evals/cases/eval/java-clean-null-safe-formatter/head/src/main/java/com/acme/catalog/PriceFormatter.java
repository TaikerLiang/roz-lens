package com.acme.catalog;

import java.math.BigDecimal;
import java.text.NumberFormat;
import java.util.Locale;

public final class PriceFormatter {

    private PriceFormatter() {
    }

    /** Formats an amount for display; a missing amount is shown as a dash. */
    public static String format(BigDecimal amount, Locale locale) {
        if (amount == null) {
            return "-";
        }
        return NumberFormat.getCurrencyInstance(locale).format(amount);
    }
}
