package main

import (
	"flag"
	"log"

	"github.com/Vin3ntKing/cpsc5260-hedged-feed/internal/feed"
)

func main() {
	id := flag.Int("id", -1, "shard ID (0, 1 or 2)")
	seed := flag.Uint64("seed", 5260, "synthetic catalog seed")
	listen := flag.String("listen", "127.0.0.1:0", "listen address")
	flag.Parse()
	if *id < 0 || *id >= feed.ShardCount {
		log.Fatal("specify -id 0, 1 or 2")
	}
	log.Fatal(feed.Serve(*listen, feed.Shard(*id, *seed)))
}
