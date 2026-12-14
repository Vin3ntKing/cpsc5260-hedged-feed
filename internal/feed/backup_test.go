package feed

import (
	"net/http"
	"net/http/httptest"
	"slices"
	"sync/atomic"
	"testing"
	"time"
)

// Servers 0–2 are primaries. Server 3 also serves logical shard 2.
func runBackup(t *testing.T, cutoff, after time.Duration, serve func(int, http.ResponseWriter, *http.Request)) Result {
	t.Helper()
	var urls []string
	var calls [4]atomic.Int32
	for id := range calls {
		s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if calls[id].Add(1) != 1 {
				t.Errorf("duplicate RPC to server %d", id)
				w.WriteHeader(http.StatusConflict)
				return
			}
			if r.Method != "POST" || r.URL.RequestURI() != "/candidates?user=42" {
				t.Errorf("bad RPC to server %d: %s %s", id, r.Method, r.URL)
			}
			serve(id, w, r)
		}))
		t.Cleanup(s.Close)
		urls = append(urls, s.URL)
	}
	h, err := CoordinatorWithBackup(urls[:3], cutoff, urls[3], after)
	if err != nil {
		t.Fatal(err)
	}
	got := requestFeed(t, h)
	for id := range calls {
		want := int32(1)
		if id == 3 && !got.BackupSent {
			want = 0
		}
		if n := calls[id].Load(); n != want {
			t.Errorf("server %d received %d RPCs, want %d", id, n, want)
		}
	}
	return got
}

func TestOnlyPendingShardTwoTriggersBackup(t *testing.T) {
	for _, tc := range []struct {
		name              string
		slowZero, failTwo bool
		want              []int
	}{
		{"all fast", false, false, []int{0, 1, 2}},
		{"slow shard zero", true, false, []int{1, 2}},
		{"early primary failure", false, true, []int{0, 1}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got := runBackup(t, 350*time.Millisecond, 150*time.Millisecond, func(id int, w http.ResponseWriter, r *http.Request) {
				switch {
				case id == 0 && tc.slowZero:
					select {
					case <-r.Context().Done():
					case <-time.After(2 * time.Second):
						t.Error("shard zero was not canceled")
					}
				case id == 2 && tc.failTwo:
					w.WriteHeader(http.StatusServiceUnavailable)
				default:
					sendJSON(w, fixture(id, id))
				}
			})
			if got.BackupSent || got.BackupWon || !slices.Equal(got.Shards, tc.want) {
				t.Fatalf("unexpected result: %+v", got)
			}
		})
	}
}

func TestBackupRace(t *testing.T) {
	for _, tc := range []struct {
		name      string
		winner    int
		failLoser bool
	}{
		{"replica wins", 3, false},
		{"primary wins", 2, false},
		{"primary fails", 3, true},
		{"replica fails", 2, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			bothStarted, loserDone := make(chan struct{}), make(chan struct{})
			var started atomic.Int32
			got := runBackup(t, 2*time.Second, 30*time.Millisecond, func(id int, w http.ResponseWriter, r *http.Request) {
				wait := func(signal <-chan struct{}) bool {
					select {
					case <-signal:
						return true
					case <-r.Context().Done():
					case <-time.After(3 * time.Second):
						t.Errorf("server %d timed out", id)
					}
					return false
				}
				if id < 2 {
					// Shard 0 can finish only if cancellation happens before the feed returns.
					if id == 1 || wait(loserDone) {
						sendJSON(w, fixture(id, id))
					}
					return
				}
				if started.Add(1) == 2 {
					close(bothStarted)
				}
				if (id == tc.winner || tc.failLoser) && !wait(bothStarted) {
					return
				}
				if id == tc.winner {
					if !tc.failLoser || wait(loserDone) {
						sendJSON(w, fixture(2, 9))
					}
					return
				}
				if tc.failLoser {
					w.WriteHeader(http.StatusServiceUnavailable)
					w.(http.Flusher).Flush()
				} else {
					select {
					case <-r.Context().Done():
					case <-time.After(3 * time.Second):
						t.Error("losing RPC still running")
					}
				}
				close(loserDone)
			})
			if !got.BackupSent || got.BackupWon != (tc.winner == 3) ||
				!slices.Equal(got.Shards, []int{0, 1, 2}) || !slices.Equal(got.Videos, fixture(2, 9).Videos) {
				t.Fatalf("unexpected result: %+v", got)
			}
		})
	}
}

func TestBothCopiesMissCutoff(t *testing.T) {
	const cutoff = 300 * time.Millisecond
	start := time.Now()
	got := runBackup(t, cutoff, 30*time.Millisecond, func(id int, w http.ResponseWriter, r *http.Request) {
		if id < 2 {
			sendJSON(w, fixture(id, id))
			return
		}
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
			t.Errorf("server %d was not canceled", id)
		}
	})
	if d := time.Since(start); d < cutoff || d >= 1500*time.Millisecond {
		t.Errorf("elapsed %v with cutoff %v", d, cutoff)
	}
	if !got.BackupSent || got.BackupWon || !slices.Equal(got.Shards, []int{0, 1}) ||
		!slices.Equal(got.Videos, fixture(1, 1).Videos) {
		t.Fatalf("unexpected partial result: %+v", got)
	}
}

func TestInvalidBackupConfig(t *testing.T) {
	shards := []string{"http://a", "http://b", "http://c"}
	for _, tc := range []struct {
		replica string
		after   time.Duration
	}{
		{"http://d", 0}, {"http://d", -time.Second}, {"http://d", time.Second},
		{"http://d", 2 * time.Second}, {shards[2], time.Millisecond}, {"not a URL", time.Millisecond},
	} {
		if _, err := CoordinatorWithBackup(shards, time.Second, tc.replica, tc.after); err == nil {
			t.Errorf("accepted invalid backup settings: %+v", tc)
		}
	}
}
