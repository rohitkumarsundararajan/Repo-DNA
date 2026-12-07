package com.repodna.api.cache;

/** HIT: the job was filled from an earlier identical analysis and is DONE. MISS: analyse as usual. */
public record FingerprintResponse(String result) {

    public static FingerprintResponse hit() {
        return new FingerprintResponse("HIT");
    }

    public static FingerprintResponse miss() {
        return new FingerprintResponse("MISS");
    }
}