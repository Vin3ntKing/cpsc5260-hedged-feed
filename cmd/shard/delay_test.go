package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestReplicaStats(t *testing.T) {
	h := withReplicaStats(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}), "example")
	send := func(method, path string, status int) string {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest(method, path, nil))
		if w.Code != status {
			t.Fatalf("%s %s got HTTP %d", method, path, w.Code)
		}
		return w.Body.String()
	}
	send("PUT", "/delay?ms=100", http.StatusNotFound)
	send("GET", "/stats", http.StatusOK)
	send("POST", "/candidates?user=1", http.StatusNoContent)
	var stats struct {
		Run      string
		Requests uint64
	}
	if err := json.Unmarshal([]byte(send("GET", "/stats", http.StatusOK)), &stats); err != nil ||
		stats.Run != "example" || stats.Requests != 1 {
		t.Fatalf("wrong replica stats: %+v (%v)", stats, err)
	}
}

func TestDelayControl(t *testing.T) {
	calls := 0
	h := withDelayControl(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		w.WriteHeader(http.StatusOK)
	}))
	set := func(ms string, wantStatus int, wantRequests uint64) {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("PUT", "/delay?ms="+ms, nil))
		if w.Code != wantStatus {
			t.Fatalf("ms=%q: got HTTP %d, want %d", ms, w.Code, wantStatus)
		}
		if wantStatus == http.StatusOK {
			var state map[string]uint64
			if err := json.Unmarshal(w.Body.Bytes(), &state); err != nil || state["requests"] != wantRequests {
				t.Fatalf("unexpected response: %s", w.Body)
			}
		}
	}
	send := func(ctx context.Context) {
		req := httptest.NewRequest("POST", "/candidates?user=42", nil).WithContext(ctx)
		h.ServeHTTP(httptest.NewRecorder(), req)
	}

	send(context.Background())
	set("10", http.StatusOK, 1)
	start := time.Now()
	send(context.Background())
	if time.Since(start) < 10*time.Millisecond || calls != 2 {
		t.Fatal("short delay did not run before ranking")
	}

	set("2000", http.StatusOK, 2)
	for _, invalid := range []string{"", "-1", "1.5", "4294967296"} {
		set(invalid, http.StatusBadRequest, 2)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer cancel()
	start = time.Now()
	send(ctx)
	if calls != 2 || time.Since(start) >= time.Second {
		t.Fatal("canceled request should stop waiting and skip ranking")
	}

	set("0", http.StatusOK, 3)
	recovery, stop := context.WithTimeout(context.Background(), time.Second)
	defer stop()
	send(recovery)
	if calls != 3 {
		t.Fatal("ranking did not resume after clearing the delay")
	}
}
