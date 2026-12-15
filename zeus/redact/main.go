// Command redact copies a Prometheus snapshot without the labels that identify
// the physical machine (serial numbers, UUIDs, disk WWNs). Samples are unchanged.
//
// Prometheus' own delete_series is not enough: compaction carries the values
// over in the new block's symbol table.
//
//	go run . <snapshot dir> <new dir>
package main

import (
	"context"
	"fmt"
	"log"
	"log/slog"
	"math"
	"os"
	"time"

	"github.com/prometheus/prometheus/model/labels"
	"github.com/prometheus/prometheus/storage"
	"github.com/prometheus/prometheus/tsdb"
	"github.com/prometheus/prometheus/tsdb/chunkenc"
)

var identifying = []string{
	"serial", "board_serial", "chassis_serial", "product_serial",
	"product_uuid", "system_uuid", "machine_id", "boot_id", "wwn",
	"board_asset_tag", "chassis_asset_tag",
}

func main() {
	if len(os.Args) != 3 {
		log.Fatal("usage: redact <snapshot dir> <new dir>")
	}
	if err := run(os.Args[1], os.Args[2]); err != nil {
		log.Fatal(err)
	}
}

func run(src, dst string) error {
	ctx := context.Background()
	quiet := slog.New(slog.DiscardHandler)
	sandbox, err := os.MkdirTemp("", "redact")
	if err != nil {
		return err
	}
	defer os.RemoveAll(sandbox)
	db, err := tsdb.OpenDBReadOnly(src, sandbox, quiet)
	if err != nil {
		return err
	}
	defer db.Close()
	q, err := db.Querier(math.MinInt64, math.MaxInt64)
	if err != nil {
		return err
	}
	defer q.Close()
	// Series arrive one after the other, so the block must span the whole run.
	w, err := tsdb.NewBlockWriter(quiet, dst, (30 * 24 * time.Hour).Milliseconds())
	if err != nil {
		return err
	}
	defer w.Close()

	all := labels.MustNewMatcher(labels.MatchRegexp, labels.MetricName, ".+")
	set := q.Select(ctx, false, nil, all)
	series, samples := 0, 0
	for set.Next() {
		lbls := labels.NewBuilder(set.At().Labels()).Del(identifying...).Labels()
		app := w.Appender(ctx)
		it := set.At().Iterator(nil)
		var ref storage.SeriesRef
		for t := it.Next(); t != chunkenc.ValNone; t = it.Next() {
			switch t {
			case chunkenc.ValFloat:
				ts, v := it.At()
				ref, err = app.Append(ref, lbls, ts, v)
			case chunkenc.ValHistogram:
				ts, h := it.AtHistogram(nil)
				ref, err = app.AppendHistogram(ref, lbls, ts, h, nil)
			case chunkenc.ValFloatHistogram:
				ts, h := it.AtFloatHistogram(nil)
				ref, err = app.AppendHistogram(ref, lbls, ts, nil, h)
			}
			if err != nil {
				return fmt.Errorf("%s: %w", lbls, err)
			}
			samples++
		}
		if err := it.Err(); err != nil {
			return err
		}
		if err := app.Commit(); err != nil {
			return err
		}
		series++
	}
	if err := set.Err(); err != nil {
		return err
	}
	if _, err := w.Flush(ctx); err != nil {
		return err
	}
	fmt.Printf("redacted copy: %d series, %d samples\n", series, samples)
	return nil
}
