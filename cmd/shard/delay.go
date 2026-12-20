package main

import (
	"encoding/json"
	"net/http"
	"strconv"
	"sync/atomic"
	"time"
)

// A remote replica exposes only its run label and physical candidate count.
// Reading the counter does not count as a candidate RPC.
func withReplicaStats(next http.Handler, run string) http.Handler {
	var requests atomic.Uint64
	mux := http.NewServeMux()
	mux.HandleFunc("GET /stats", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"run": run, "requests": requests.Load()})
	})
	mux.HandleFunc("POST /candidates", func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		next.ServeHTTP(w, r)
	})
	return mux
}

// Only the selected local shard gets this wrapper. Each candidate request
// samples the delay once, so a phase change does not alter in-flight work.
func withDelayControl(next http.Handler) http.Handler {
	var delayMS atomic.Uint32
	var requests atomic.Uint64
	mux := http.NewServeMux()
	mux.HandleFunc("PUT /delay", func(w http.ResponseWriter, r *http.Request) {
		ms, err := strconv.ParseUint(r.URL.Query().Get("ms"), 10, 32)
		if err != nil {
			http.Error(w, "expected non-negative integer ms", http.StatusBadRequest)
			return
		}
		delayMS.Store(uint32(ms))
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]uint64{"delay_ms": ms, "requests": requests.Load()})
	})
	mux.HandleFunc("POST /candidates", func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if ms := delayMS.Load(); ms > 0 {
			timer := time.NewTimer(time.Duration(ms) * time.Millisecond)
			defer timer.Stop()
			select {
			case <-r.Context().Done():
				return
			case <-timer.C:
			}
		}
		next.ServeHTTP(w, r)
	})
	return mux
}
