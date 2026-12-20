package com.acme.accounts;

public class AccessPolicy {

    public boolean canDelete(Account account, String role) {
        if ("admin".equals(role)) {
            return true;
        }
        return account.ownerRole().equals(role);
    }
}
