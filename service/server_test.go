package main

import (
	"encoding/json"
	"maps"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
)

const validEvent = `{"session_id":"call-123","event_type":"call.started"}`

func do(h http.Handler, method, path, body string) *httptest.ResponseRecorder {
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(method, path, strings.NewReader(body)))
	return rec
}

func getStats(t *testing.T, h http.Handler) map[string]int {
	t.Helper()
	rec := do(h, http.MethodGet, "/stats", "")
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /stats: got status %d, want 200", rec.Code)
	}
	var stats map[string]int
	if err := json.Unmarshal(rec.Body.Bytes(), &stats); err != nil {
		t.Fatalf("GET /stats: invalid JSON %q: %v", rec.Body, err)
	}
	return stats
}

func TestValidEventIsAccepted(t *testing.T) {
	if rec := do(NewServer(), http.MethodPost, "/events", validEvent); rec.Code != http.StatusAccepted {
		t.Fatalf("got status %d, want 202", rec.Code)
	}
}

func TestInvalidEventIsRejectedAndNotCounted(t *testing.T) {
	cases := map[string]string{
		"empty body":         ``,
		"malformed JSON":     `{"session_id":`,
		"not an object":      `["call.started"]`,
		"null":               `null`,
		"missing session_id": `{"event_type":"call.started"}`,
		"missing event_type": `{"session_id":"call-123"}`,
		"blank event_type":   `{"session_id":"call-123","event_type":"  "}`,
		"wrong field type":   `{"session_id":123,"event_type":"call.started"}`,
		"two JSON values":    validEvent + validEvent,
		"body too large":     `{"session_id":"` + strings.Repeat("x", maxBodyBytes) + `","event_type":"call.started"}`,
	}
	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			h := NewServer()
			if rec := do(h, http.MethodPost, "/events", body); rec.Code != http.StatusBadRequest {
				t.Errorf("got status %d, want 400", rec.Code)
			}
			if stats := getStats(t, h); len(stats) != 0 {
				t.Errorf("invalid event was counted: %v", stats)
			}
		})
	}
}

func TestStatsCountsEventsByType(t *testing.T) {
	h := NewServer()
	do(h, http.MethodPost, "/events", validEvent)
	do(h, http.MethodPost, "/events", validEvent)
	do(h, http.MethodPost, "/events", `{"session_id":"call-123","event_type":"call.ended"}`)

	want := map[string]int{"call.started": 2, "call.ended": 1}
	if got := getStats(t, h); !maps.Equal(got, want) {
		t.Fatalf("got %v, want %v", got, want)
	}
}

func TestHealthz(t *testing.T) {
	if rec := do(NewServer(), http.MethodGet, "/healthz", ""); rec.Code != http.StatusOK {
		t.Fatalf("got status %d, want 200", rec.Code)
	}
}

// Writes and reads overlap on purpose: run with -race to detect unsafe access.
func TestConcurrentRequestsLoseNoEvents(t *testing.T) {
	const workers, perWorker = 50, 100
	h := NewServer()

	var wg sync.WaitGroup
	for range workers {
		wg.Go(func() {
			for range perWorker {
				do(h, http.MethodPost, "/events", validEvent)
				do(h, http.MethodGet, "/stats", "")
			}
		})
	}
	wg.Wait()

	if got := getStats(t, h)["call.started"]; got != workers*perWorker {
		t.Fatalf("got %d events, want %d", got, workers*perWorker)
	}
}
