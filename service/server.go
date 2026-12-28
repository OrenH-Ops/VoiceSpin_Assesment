package main

import (
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"log"
	"maps"
	"net/http"
	"strings"
	"sync"
)

// These limits bound the memory that clients can make the service use.
const (
	maxBodyBytes      = 64 << 10
	maxEventTypeBytes = 128
	maxEventTypes     = 1000
)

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
	if !s.count(ev.EventType) {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "too many distinct event types"})
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]string{"status": "accepted"})
}

// count adds one event. It returns false if eventType is new and the limit of
// distinct types has been reached.
func (s *server) count(eventType string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, known := s.counts[eventType]; !known && len(s.counts) >= maxEventTypes {
		return false
	}
	s.counts[eventType]++
	return true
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
// Unlike encoding/json, v2 rejects duplicate keys, keys in the wrong case,
// invalid UTF-8 and trailing data. automation/summary.py applies the same rules.
func decodeEvent(body io.Reader) (event, error) {
	var ev event
	if err := json.UnmarshalRead(body, &ev); err != nil {
		return event{}, errors.New("body must be a single valid JSON event")
	}
	if strings.TrimSpace(ev.SessionID) == "" {
		return event{}, errors.New("session_id is required")
	}
	if strings.TrimSpace(ev.EventType) == "" {
		return event{}, errors.New("event_type is required")
	}
	if len(ev.EventType) > maxEventTypeBytes {
		return event{}, fmt.Errorf("event_type must not exceed %d bytes", maxEventTypeBytes)
	}
	return ev, nil
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if err := json.MarshalWrite(w, body); err != nil {
		log.Printf("write response: %v", err)
	}
}
