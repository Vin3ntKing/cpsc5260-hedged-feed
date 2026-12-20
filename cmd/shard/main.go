package main

import (
	"flag"
	"log"
	"net"
	"net/http"
	"os"

	"github.com/Vin3ntKing/cpsc5260-hedged-feed/internal/feed"
)

func main() {
	id := flag.Int("id", -1, "shard ID (0, 1 or 2)")
	seed := flag.Uint64("seed", 5260, "synthetic catalog seed")
	owners := flag.String("owners", "", "JSON array of shard IDs in video ID order (default round robin)")
	listen := flag.String("listen", "127.0.0.1:0", "listen address")
	enableDelay := flag.Bool("enable-delay", false, "allow local PUT /delay?ms=N for experiments")
	statsID := flag.String("stats-id", "", "enable a read-only GET /stats counter for this replica run")
	flag.Parse()
	if *id < 0 || *id >= feed.ShardCount {
		log.Fatal("specify -id 0, 1 or 2")
	}
	var handler http.Handler
	if *owners == "" {
		handler = feed.Shard(*id, *seed)
	} else {
		data, err := os.ReadFile(*owners)
		if err != nil {
			log.Fatal(err)
		}
		handler, err = feed.ShardWithOwners(*id, *seed, data)
		if err != nil {
			log.Fatalf("invalid -owners file: %v", err)
		}
	}
	if *statsID != "" {
		if *enableDelay {
			log.Fatal("read-only replica stats cannot be combined with delay control")
		}
		handler = withReplicaStats(handler, *statsID)
	}
	if *enableDelay {
		host, _, err := net.SplitHostPort(*listen)
		if err != nil || !net.ParseIP(host).IsLoopback() {
			log.Fatal("-enable-delay requires a loopback IP address")
		}
		handler = withDelayControl(handler)
	}
	log.Fatal(feed.Serve(*listen, handler))
}
