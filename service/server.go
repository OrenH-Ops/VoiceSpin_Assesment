package main

import (
	"encoding/json"
	"errors"
	"io"
	"log"
	"maps"
	"net/http"
	"strings"
	"sync"
)

const maxBodyBytes = 64 << 10

type event struct {
	SessionID string `json:"session_id"`
	EventType string `json:"event_type"`
}

// server keeps the number of accepted events per event type.
// net/http runs every request in its own goroutine, so mu must be held for
// any access to counts.
type server struct {
	mu     sync.RWMutex
	counts map[string]int
}

// NewServer returns the HTTP handler of the service with empty counters.
func NewServer() http.Handler {
	s := &server{counts: make(map[string]int)}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /events", s.postEvent)
	mux.HandleFunc("GET /stats", s.getStats)
	mux.HandleFunc("GET /healthz", getHealthz)
	return mux
}

func (s *server) postEvent(w http.ResponseWriter, r *http.Request) {
	ev, err := decodeEvent(http.MaxBytesReader(w, r.Body, maxBodyBytes))
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}

	s.mu.Lock()
	s.counts[ev.EventType]++
	s.mu.Unlock()

	writeJSON(w, http.StatusAccepted, map[string]string{"status": "accepted"})
}

func (s *server) getStats(w http.ResponseWriter, _ *http.Request) {
	// Copy under the lock, so a slow client cannot block writers.
	s.mu.RLock()
	snapshot := maps.Clone(s.counts)
	s.mu.RUnlock()

	writeJSON(w, http.StatusOK, snapshot)
}

func getHealthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

// decodeEvent reads exactly one JSON event and validates its required fields.
func decodeEvent(body io.Reader) (event, error) {
	var ev event
	dec := json.NewDecoder(body)
	if err := dec.Decode(&ev); err != nil {
		return event{}, errors.New("body must be a valid JSON event")
	}
	if _, err := dec.Token(); err != io.EOF {
		return event{}, errors.New("body must contain a single JSON event")
	}
	if strings.TrimSpace(ev.SessionID) == "" {
		return event{}, errors.New("session_id is required")
	}
	if strings.TrimSpace(ev.EventType) == "" {
		return event{}, errors.New("event_type is required")
	}
	return ev, nil
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.NewEncoder(w).Encode(body); err != nil {
		log.Printf("write response: %v", err)
	}
}
