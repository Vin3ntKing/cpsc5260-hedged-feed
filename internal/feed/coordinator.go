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

func Coordinator(shards []string, cutoff time.Duration) (http.Handler, error) {
	if len(shards) != ShardCount || cutoff <= 0 {
		return nil, fmt.Errorf("expected %d shard URLs and a positive cutoff", ShardCount)
	}
	var endpoints [ShardCount]string
	seen := make(map[string]bool)
	for i, address := range shards {
		u, err := url.Parse(address)
		if err != nil || u.Scheme != "http" || u.Hostname() == "" || u.User != nil ||
			(u.Path != "" && u.Path != "/") || u.RawQuery != "" || u.Fragment != "" || seen[u.Host] {
			return nil, fmt.Errorf("invalid or duplicate HTTP endpoint for shard %d", i)
		}
		seen[u.Host] = true
		endpoints[i] = "http://" + u.Host + "/candidates?user="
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
		result := collect(ctx, client, endpoints, user)
		if len(result.Shards) == 0 {
			http.Error(w, "no shard responded successfully", http.StatusServiceUnavailable)
			return
		}
		sendJSON(w, result)
	})
	return mux, nil
}

func collect(ctx context.Context, client *http.Client, endpoints [ShardCount]string, user uint64) Result {
	// A late worker can always publish its single result, even after cutoff.
	replies := make(chan shardResponse, ShardCount)
	for id, endpoint := range endpoints {
		go func() {
			replies <- queryShard(ctx, client, id, endpoint+strconv.FormatUint(user, 10))
		}()
	}

	var byShard [ShardCount][]Video
	deadline, _ := ctx.Deadline()
collecting:
	for range endpoints {
		select {
		case <-ctx.Done():
			break collecting
		case reply := <-replies:
			if !time.Now().Before(deadline) {
				break collecting
			}
			if len(reply.Videos) > 0 {
				byShard[reply.Shard] = reply.Videos
			}
		}
	}
	var result Result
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
