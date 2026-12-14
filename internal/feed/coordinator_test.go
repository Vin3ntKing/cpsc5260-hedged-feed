package feed

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"slices"
	"sync/atomic"
	"testing"
	"time"
)

func newTestCoordinator(t *testing.T, cutoff time.Duration, serve func(int, http.ResponseWriter, *http.Request)) http.Handler {
	t.Helper()
	var urls []string
	for id := range ShardCount {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			serve(id, w, r)
		}))
		t.Cleanup(server.Close)
		urls = append(urls, server.URL)
	}
	h, err := Coordinator(urls, cutoff)
	if err != nil {
		t.Fatal(err)
	}
	return h
}

func requestFeed(t *testing.T, h http.Handler) Result {
	t.Helper()
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "/feed?user=42", nil))
	if w.Code != http.StatusOK {
		t.Fatalf("status %d: %s", w.Code, w.Body)
	}
	var result Result
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	return result
}

func fixture(shard, score int) shardResponse {
	videos := make([]Video, K)
	for i := range videos {
		videos[i] = Video{1 + shard + ShardCount*i, score}
	}
	return shardResponse{shard, videos}
}

func TestParallelSingleRPC(t *testing.T) {
	var calls [ShardCount]atomic.Int32
	var arrived atomic.Int32
	release := make(chan struct{})
	h := newTestCoordinator(t, 2*time.Second, func(id int, w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.RequestURI() != "/candidates?user=42" {
			t.Errorf("unexpected RPC: %s %s", r.Method, r.URL)
		}
		calls[id].Add(1)
		// Sequential fan-out cannot get past this barrier.
		if arrived.Add(1) == ShardCount {
			close(release)
		}
		select {
		case <-release:
			sendJSON(w, fixture(id, 7))
		case <-r.Context().Done():
			return
		}
	})
	result := requestFeed(t, h)
	if !slices.Equal(result.Shards, []int{0, 1, 2}) || len(result.Videos) != K {
		t.Fatalf("incomplete: %+v", result)
	}
	for id := range calls {
		if n := calls[id].Load(); n != 1 {
			t.Fatalf("shard %d got %d RPCs, want 1", id, n)
		}
	}
	for i, v := range result.Videos {
		if v != (Video{i + 1, 7}) {
			t.Fatalf("all tied: %v", result.Videos)
		}
	}
}

func TestOneShardCanSupplyAllTen(t *testing.T) {
	h := newTestCoordinator(t, 2*time.Second, func(id int, w http.ResponseWriter, r *http.Request) {
		sendJSON(w, fixture(id, id))
	})
	result := requestFeed(t, h)
	if !slices.Equal(result.Shards, []int{0, 1, 2}) || !slices.Equal(result.Videos, fixture(2, 2).Videos) {
		t.Fatalf("unexpected result: %+v", result)
	}
}

func TestCutoffReturnsOnlyAvailableShards(t *testing.T) {
	canceled := make(chan struct{})
	h := newTestCoordinator(t, 250*time.Millisecond, func(id int, w http.ResponseWriter, r *http.Request) {
		if id == 2 {
			select {
			case <-r.Context().Done():
				close(canceled)
			case <-time.After(3 * time.Second):
				t.Error("pending RPC was not canceled")
			}
			return
		}
		sendJSON(w, fixture(id, id))
	})
	result := requestFeed(t, h)
	if !slices.Equal(result.Shards, []int{0, 1}) || !slices.Equal(result.Videos, fixture(1, 1).Videos) {
		t.Fatalf("unexpected partial result: %+v", result)
	}
	select {
	case <-canceled:
	case <-time.After(time.Second):
		t.Fatal("pending RPC still running")
	}
}

func TestNoValidShard(t *testing.T) {
	h := newTestCoordinator(t, time.Second, func(id int, w http.ResponseWriter, r *http.Request) {
		switch id {
		case 0:
			http.Error(w, "unavailable", http.StatusServiceUnavailable)
		case 1:
			sendJSON(w, fixture(0, 9)) // incorrect shard ID
		case 2:
			sendJSON(w, shardResponse{Shard: 2}) // missing list
		}
	})
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "/feed?user=42", nil))
	if w.Code != http.StatusServiceUnavailable {
		t.Fatalf("got %d, want 503", w.Code)
	}
}
