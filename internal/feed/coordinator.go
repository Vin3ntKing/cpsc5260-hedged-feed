package feed

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"time"
)

const replicatedShard = 2

type backupPolicy struct {
	endpoint string
	after    time.Duration
}

func Coordinator(shards []string, cutoff time.Duration) (http.Handler, error) {
	return coordinator(shards, cutoff, backupPolicy{})
}

// CoordinatorWithBackup permits a single extra attempt for shard 2.
func CoordinatorWithBackup(shards []string, cutoff time.Duration, replica string, hedgeAfter time.Duration) (http.Handler, error) {
	if replica == "" || hedgeAfter <= 0 || hedgeAfter >= cutoff {
		return nil, fmt.Errorf("specify a replica and a positive hedge delay below the collection cutoff")
	}
	return coordinator(shards, cutoff, backupPolicy{endpoint: replica, after: hedgeAfter})
}

func coordinator(shards []string, cutoff time.Duration, backup backupPolicy) (http.Handler, error) {
	if len(shards) != ShardCount || cutoff <= 0 {
		return nil, fmt.Errorf("expected %d shard URLs and a positive cutoff", ShardCount)
	}
	var endpoints [ShardCount]string
	seen := make(map[string]bool)
	addresses := shards
	if backup.endpoint != "" {
		addresses = append(shards[:len(shards):len(shards)], backup.endpoint)
	}
	for i, address := range addresses {
		u, err := url.Parse(address)
		if err != nil || u.Scheme != "http" || u.Hostname() == "" || u.User != nil ||
			(u.Path != "" && u.Path != "/") || u.RawQuery != "" || u.Fragment != "" || seen[u.Host] {
			return nil, fmt.Errorf("invalid or duplicate HTTP endpoint for shard %d", i)
		}
		seen[u.Host] = true
		endpoint := "http://" + u.Host + "/candidates?user="
		if i == ShardCount {
			backup.endpoint = endpoint
		} else {
			endpoints[i] = endpoint
		}
	}

	// A redirect would introduce a second RPC.
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /feed", func(w http.ResponseWriter, r *http.Request) {
		user, ok := parseUser(w, r)
		if !ok {
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), cutoff)
		defer cancel()
		result := collect(ctx, client, endpoints, user, backup)
		if len(result.Shards) == 0 {
			http.Error(w, "no shard responded successfully", http.StatusServiceUnavailable)
			return
		}
		sendJSON(w, result)
	})
	return mux, nil
}

func collect(ctx context.Context, client *http.Client, endpoints [ShardCount]string, user uint64, backup backupPolicy) Result {
	type event struct {
		id      int
		videos  []Video
		replica bool
		trigger bool
	}
	// One FIFO for completions and the trigger keeps an already delivered
	// primary response ahead of the timer. Even late senders have room.
	events := make(chan event, ShardCount+2)
	targetCtx, cancelTarget := context.WithCancel(ctx)
	defer cancelTarget()
	var active [ShardCount]int
	userID := strconv.FormatUint(user, 10)
	start := func(id int, endpoint string, replica bool) {
		active[id]++
		callCtx := ctx
		if id == replicatedShard {
			callCtx = targetCtx
		}
		go func() {
			reply := queryShard(callCtx, client, id, endpoint+userID)
			events <- event{id: id, videos: reply.Videos, replica: replica}
		}()
	}
	if backup.endpoint != "" {
		timer := time.AfterFunc(backup.after, func() { events <- event{trigger: true} })
		defer timer.Stop()
	}
	for id, endpoint := range endpoints {
		start(id, endpoint, false)
	}
	var byShard [ShardCount][]Video
	var result Result
	deadline, _ := ctx.Deadline()
collecting:
	for remaining := ShardCount; remaining > 0; {
		select {
		case <-ctx.Done():
			break collecting
		case e := <-events:
			if ctx.Err() != nil || !time.Now().Before(deadline) {
				break collecting
			}
			if e.trigger {
				if active[replicatedShard] > 0 {
					result.BackupSent = true
					start(replicatedShard, backup.endpoint, true)
				}
				continue
			}
			if byShard[e.id] != nil {
				continue // The other copy already won.
			}
			active[e.id]--
			if len(e.videos) == 0 && active[e.id] > 0 {
				continue // An error cannot beat an outstanding attempt.
			}
			remaining--
			byShard[e.id] = e.videos
			if e.id == replicatedShard {
				result.BackupWon = e.replica && len(e.videos) > 0
				cancelTarget()
			}
		}
	}
	for id, videos := range byShard {
		if len(videos) > 0 {
			result.Shards = append(result.Shards, id)
			result.Videos = append(result.Videos, videos...)
		}
	}
	result.Videos = top10(result.Videos)
	return result
}

// A failed RPC contributes no candidates. Each shard owns at least K videos.
func queryShard(ctx context.Context, client *http.Client, id int, endpoint string) shardResponse {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, nil)
	if err != nil {
		return shardResponse{}
	}
	resp, err := client.Do(req)
	if err != nil {
		return shardResponse{}
	}
	defer resp.Body.Close()
	var reply shardResponse
	if resp.StatusCode != http.StatusOK || json.NewDecoder(resp.Body).Decode(&reply) != nil ||
		reply.Shard != id || len(reply.Videos) != K {
		return shardResponse{}
	}
	return reply
}
