package com.repodna.api.job;

/** A user reached a submit limit. Answered with 429 and a Retry-After header. */
public class SubmitLimitExceededException extends RuntimeException {

    private final long retryAfterSeconds;

    public SubmitLimitExceededException(String message, long retryAfterSeconds) {
        super(message);
        this.retryAfterSeconds = retryAfterSeconds;
    }

    public long getRetryAfterSeconds() {
        return retryAfterSeconds;
    }
}
