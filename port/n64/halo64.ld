/* The program's linker script (tools/n64_build.py, port.json "linker_script"):
 * libdragon's n64.ld (originally based on n64ld.x by Frank Somers, with
 * modifications by hcs, released under the Unlicense) with the program laid
 * out for the N64's caches.
 *
 * The VR4300's caches are direct-mapped: 16 KB of code and 8 KB of data, so
 * a function or a variable shares its cache line with everything 16 KB (or
 * 8 KB) away. Where the code and the data that run every frame land decides
 * how often they push each other out, and a change anywhere in front of them
 * used to move all of them: in the emulator (ares) a change of only cold code
 * (newlib's scanning, the menu compiled for size) made the objects pass
 * 0.56 to 0.71 ms slower (by build), all of it placement. So:
 *
 * 1. Cold code goes last, in .cold: what the program keeps of the menu and its
 *    memory (n64_menu_store.c, n64_menu_memory.c), the module loader
 *    and n64_cold.c (the COLD files: the same list in each EXCLUDE_FILE
 *    below), main (with its read-only data) and the constructors
 *    (.text.startup), and newlib's members but those a game's frame runs
 *    (the HOT NEWLIB list, its file reads last in .text). The code and the
 *    read-only data of a game's frames stay in front, in the link's order,
 *    and keep their places when cold code changes.
 * 2. The members of the HOT NEWLIB and NEWLIB DATA lists go one by one, in
 *    the lists' order (the other newlib members follow the link's order):
 *    the link pulls an archive's members in an order that any call added or
 *    removed elsewhere can change. The code of HOT NEWLIB stays with the
 *    code of a game's frames. newlib's read-only data, data and .bss open
 *    .cold, the members of the NEWLIB DATA list first, before the cold code
 *    and the strings (the link merges equal strings across an output
 *    section).
 * 3. The COLD files' data and .bss go to .cold too, after newlib's.
 * 4. The data (.data, small data, .bss) goes first, at the bottom of RAM,
 *    and the read-only data after it, both before the code: they keep their
 *    addresses, and so their places in the data cache, regardless of the
 *    size of the code. That costs no memory.
 * 5. The heap starts at HEAP_PLACE, modulo 8 KB, after the code: the first
 *    blocks (the pools made at start-up, then the maps' home) keep their
 *    places too. The gap before it costs 0 to 8 KB of heap, by program. The
 *    stack's place is n64_main.c's GAME_STACK_PLACE. The two places were
 *    chosen together, out of 256 pairs, by the least cache cost in eight
 *    scenes of both cartridges: choose them again when .data, the small data
 *    or .bss change much.
 * 6. The small data and small .bss of newlib (NEWLIB DATA first) and of the
 *    COLD files close .sdata and .sbss, each in a reserved space of a fixed
 *    size (COLD_SMALL_DATA, COLD_SMALL_BSS): a change of that small data
 *    does not move the rest. A link fails ("cannot move location counter
 *    backwards") when it outgrows its space: make the space larger then.
 * 7. The functions a frame runs come first in .text, each at a place of its
 *    own in the instruction cache, with others in the room between them
 *    (port/n64/order/<cartridge>.ld, if the cartridge has one: made by
 *    tools/n64/function_order.py).
 *
 * Keep a file out of COLD if a game's frame runs it; add a newlib member to
 * HOT NEWLIB if a game's frame runs it, and to NEWLIB DATA if it has data.
 * Not covered: a change of cold code that calls a function outside the COLD
 * files for the first time, or no longer calls one, links or drops that
 * function in front, and the code after it moves.
 */

OUTPUT_FORMAT ("elf32-bigmips", "elf32-bigmips", "elf32-littlemips")
OUTPUT_ARCH (mips)
EXTERN (_start)
ENTRY (_start)

COLD_SMALL_DATA = 768;
COLD_SMALL_BSS = 128;

/* the heap's start, modulo 8 KB (5 above) */
HEAP_PLACE = 0x200;

PHDRS
{
    irq PT_LOAD AT ( 0x80000000 );
    data PT_LOAD AT ( 0x80000400 );
    main PT_LOAD;
}

SECTIONS {
    .intvectors 0x80000000 : {
        . = ALIGN(32);
        KEEP(*(.intvectors))
        __intvectors_end = .;
    } :irq

    /* Data section: at the start of RAM, before the code (4 above).
    * Gather all initialised data together.  The memory layout
    * will place the global initialised data at the lowest addrs.
    * The lit8, lit4, sdata and sbss sections have to be placed
    * together in that order from low to high addrs with the _gp symbol
    * positioned (aligned) at the start of the sdata section.
    * We then finish off with the standard bss section
    */
    .data 0x80000400 : {
        __data_start = .;
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.data)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.data.*)
        KEEP(*(keep.data.*))
        *(.gnu.linkonce.d.*)
        . = ALIGN(8);
    } :data

    .tdata : {
        __tls_base = .;
        __tdata_start = .;
        *(.tdata)
        *(.tdata.*)
        *(.gnu.linkonce.td.*)
        __tdata_end = .;
    }

    .tbss : {
        __tbss_start = .;
        *(.tbss)
        *(.tbss.*)
        *(.gnu.linkonce.tb.*)
        . = ALIGN(8);
        __tbss_end = .;
        __tls_end = .;
    }

    /* Fix dot for TBSS Sections */
    . = .+(__tbss_end-__tbss_start);

    /* Small data START */

    /* (the small data of newlib, NEWLIB DATA first, and of the COLD files
    last, in a reserved space of COLD_SMALL_DATA bytes) */
    .sdata : {
        _gp = . + 0x8000;
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.sdata)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.sdata.*)
        *(.gnu.linkonce.s.*)
        __cold_small_data = .;
        *libc.a:libc_a-impure.o(.sdata .sdata.*)
        *libc.a:libc_a-mallocr.o(.sdata .sdata.*)
        *libc.a:libc_a-locale.o(.sdata .sdata.*)
        *libc.a:libc_a-findfp.o(.sdata .sdata.*)
        *libc.a:libc_a-reent.o(.sdata .sdata.*)
        *libc.a:libc_a-__call_atexit.o(.sdata .sdata.*)
        *libc.a:libc_a-ctype_.o(.sdata .sdata.*)
        *libc.a:libc_a-mprec.o(.sdata .sdata.*)
        *libc.a:libc_a-dtoa.o(.sdata .sdata.*)
        *libc.a:libc_a-svfprintf.o(.sdata .sdata.*)
        *libc.a:libc_a-strerror.o(.sdata .sdata.*)
        *libc.a:*(.sdata .sdata.*)
        *(.sdata .sdata.*)
        . = __cold_small_data + COLD_SMALL_DATA;
        . = ALIGN(8);
    }

    .lit8 : {
        *(.lit8)
        . = ALIGN(8);
    }
    .lit4 : {
        *(.lit4)
        . = ALIGN(8);
    }

    . = ALIGN(8);
    __data_end = .;

    /* Here the ROM is finished. The rest is just in RAM */
    . = ALIGN(8);
    __rom_end = .;

    /* (the small .bss of newlib, NEWLIB DATA first, and of the COLD files
    last, in a reserved space of COLD_SMALL_BSS bytes) */
    .sbss : {
         __bss_start = .;
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.sbss)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.sbss.*)
        *(.gnu.linkonce.sb.*)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.scommon)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.scommon.*)
        __cold_small_bss = .;
        *libc.a:libc_a-impure.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-mallocr.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-locale.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-findfp.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-reent.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-__call_atexit.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-ctype_.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-mprec.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-dtoa.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-svfprintf.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:libc_a-strerror.o(.sbss .sbss.* .scommon .scommon.*)
        *libc.a:*(.sbss .sbss.* .scommon .scommon.*)
        *(.sbss .sbss.* .scommon .scommon.*)
        . = __cold_small_bss + COLD_SMALL_BSS;
    }

    /* Small data END */

    . = ALIGN(8);
    .bss : {
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.bss)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.bss*)
        *(.gnu.linkonce.b.*)
        *(COMMON)
        . = ALIGN(8);
        __th_tdata_copy = .;
        . = .+(__tdata_end-__tdata_start);
        . = ALIGN(8);
    }

    . = ALIGN(8);

    /* the read-only data of a game's frames: the same exclusions, and
    main's own (the third statement's patterns are every .rodata.* name but
    .rodata.main and .rodata.main.*), left to .cold */
    .rodata : {
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.rdata)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.rodata)
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.rodata.[!m]* .rodata.m[!a]* .rodata.ma[!i]* .rodata.mai[!n]* .rodata.main[!.]* .rodata.m .rodata.ma .rodata.mai)
        KEEP(*(keep.rodata.*))
        *(.gnu.linkonce.r.*)
        . = ALIGN(4);
        __tdata_align = .;
        LONG (ALIGNOF(.tdata));
        . = ALIGN(8);
    } :main

    /* the code of a game's frames: all code but the COLD files, newlib's
    members but HOT NEWLIB, and .text.startup (the third statement's patterns
    are every .text.* name but .text.startup and .text.startup.*), left to
    .cold */
    .text : {
        __text_start = .;
        *(.boot)
        . = ALIGN(16);
        /* the functions a frame runs, each at its place in the instruction
        cache, and others between them (port/n64/order, made by
        tools/n64/function_order.py; empty for a cartridge that has none:
        tools/n64_build.py). The lines below take what it does not name */
        INCLUDE function_order.ld
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.text)
        /* HOT NEWLIB, in this order */
        *libc.a:libc_a-memset.o(.text .text.*)
        *libc.a:libc_a-memcpy.o(.text .text.*)
        *libc.a:libc_a-memmove.o(.text .text.*)
        *libc.a:libc_a-memcmp.o(.text .text.*)
        *libc.a:libc_a-memchr.o(.text .text.*)
        *libc.a:libc_a-strlen.o(.text .text.*)
        *libc.a:libc_a-strcmp.o(.text .text.*)
        *libc.a:libc_a-strncmp.o(.text .text.*)
        *libc.a:libc_a-strcpy.o(.text .text.*)
        *libc.a:libc_a-strncpy.o(.text .text.*)
        *libc.a:libc_a-strchr.o(.text .text.*)
        *libc.a:libc_a-strrchr.o(.text .text.*)
        *libc.a:libc_a-strcat.o(.text .text.*)
        *libc.a:libc_a-strncat.o(.text .text.*)
        *libc.a:libc_a-strlcpy.o(.text .text.*)
        *libc.a:libc_a-strstr.o(.text .text.*)
        *libc.a:libc_a-mallocr.o(.text .text.*)
        *libc.a:libc_a-freer.o(.text .text.*)
        *libc.a:libc_a-reallocr.o(.text .text.*)
        *libc.a:libc_a-callocr.o(.text .text.*)
        *libc.a:libc_a-malignr.o(.text .text.*)
        *libc.a:libc_a-msizer.o(.text .text.*)
        *libc.a:libc_a-malloc.o(.text .text.*)
        *libc.a:libc_a-realloc.o(.text .text.*)
        *libc.a:libc_a-calloc.o(.text .text.*)
        *libc.a:libc_a-malign.o(.text .text.*)
        *libc.a:libc_a-msize.o(.text .text.*)
        *libc.a:libc_a-mlock.o(.text .text.*)
        *libc.a:libc_a-qsort.o(.text .text.*)
        *libc.a:libc_a-rand.o(.text .text.*)
        *libc.a:libc_a-snprintf.o(.text .text.*)
        *libc.a:libc_a-sprintf.o(.text .text.*)
        *libc.a:libc_a-vsnprintf.o(.text .text.*)
        *libc.a:libc_a-vasnprintf.o(.text .text.*)
        *libc.a:libc_a-svfprintf.o(.text .text.*)
        *libc.a:libc_a-ssputs_r.o(.text .text.*)
        *libc.a:libc_a-ssprint_r.o(.text .text.*)
        *libc.a:libc_a-dtoa.o(.text .text.*)
        *libc.a:libc_a-mprec.o(.text .text.*)
        *libc.a:libc_a-localeconv.o(.text .text.*)
        *libc.a:libc_a-errno.o(.text .text.*)
        /* libdragon's out-of-line copy of an inline function that the COLD
        files, compiled for size, call where the code of a game's frames
        inlines it: always kept, here, so that its arrival does not move the
        code after it */
        KEEP(*libdragon.a:rdpq_rect.o(.text.__rdpq_fill_rectangle_fx))
        EXCLUDE_FILE(*n64_menu_store.o *n64_menu_memory.o *n64_module.o *n64_cold.o *libc.a:*) *(.text.[!s]* .text.s[!t]* .text.st[!a]* .text.sta[!r]* .text.star[!t]* .text.start[!u]* .text.startu[!p]* .text.startup[!.]* .text.s .text.st .text.sta .text.star .text.start .text.startu)
        /* HOT NEWLIB's file reads (the streams' fseek and fread), in this
        order, last: a change of them moves no code in front */
        *libc.a:libc_a-fread.o(.text .text.*)
        *libc.a:libc_a-fseek.o(.text .text.*)
        *libc.a:libc_a-fseeko.o(.text .text.*)
        *libc.a:libc_a-refill.o(.text .text.*)
        *libc.a:libc_a-stdio.o(.text .text.*)
        *libc.a:libc_a-readr.o(.text .text.*)
        *libc.a:libc_a-lseekr.o(.text .text.*)
        *libc.a:libc_a-fflush.o(.text .text.*)
        *libc.a:libc_a-makebuf.o(.text .text.*)
        KEEP(*(keep.text.*))
        *(.init)
        *(.fini)
        *(.gnu.linkonce.t.*)
        . = ALIGN(16);
    } :main

   .eh_frame_hdr : { *(.eh_frame_hdr) }
   .eh_frame : {
        __EH_FRAME_BEGIN__ = .; /* Define symbol for accessing eh_frame section */
        KEEP (*(.eh_frame))
    }
   .gcc_except_table : { *(.gcc_except_table*) }
   .jcr : { KEEP (*(.jcr)) }

    /* newlib's read-only data, data and .bss (NEWLIB DATA in this order,
    then the other members), the COLD files' data and .bss, then the cold
    code and the read-only data the sections above left out, strings last;
    in libdragon's code range (__text_end) for its backtraces. (.bss here
    is zeros in the program's image, loaded with it.) */
    .cold : {
        *libc.a:libc_a-impure.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-mallocr.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-locale.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-findfp.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-reent.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-__call_atexit.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-ctype_.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-mprec.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-dtoa.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-svfprintf.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:libc_a-strerror.o(.rdata .rodata .data .data.* .bss .bss.*)
        *libc.a:*(.rdata .rodata .data .data.* .bss .bss.*)
        *n64_menu_store.o(.data .data.* .bss .bss.*)
        *n64_menu_memory.o(.data .data.* .bss .bss.*)
        *n64_module.o(.data .data.* .bss .bss.*)
        *n64_cold.o(.data .data.* .bss .bss.*)
        *(.text .text.*)
        *(.rdata .rodata .rodata.*)
        . = ALIGN(16);
        __text_end  = .;
    }

    /* This is important to keep __CTOR_END__ consistent */
    . = ALIGN(4);

    .ctors : {
        __CTOR_LIST__ = .;
        /* Actually we should place the count here like;

        LONG((__CTOR_END__ - __CTOR_LIST__) / 4 - 2)

        but g++ seem to already do this (though incorrectly placing an 0xFFFFFFFF)
        and that breaks things if we also add it. Ideally this should be parsed
        by the code but we already know the end as well.

        The new build system links everything via g++ by default and should use
        __wrap___do_global_ctors and enables it via the --wrap linker option.
        When linking with ld, we should use __do_global_ctors, which is the default
        if you don't provide the --wrap option. */
        KEEP(*(EXCLUDE_FILE (*crtend.o) .ctors))
        KEEP(*(SORT(.ctors.*)))
        KEEP(*crtend.o(.ctors))
         /* Similarly we should have a;

        LONG(0)

        here, and g++ seem to insert it at __CTOR_END__ */
        __CTOR_END__ = .;
    }

    /* the heap's start (HEAP_START_ADDR is __bss_end) at its place */
    . = . + ((HEAP_PLACE - .) & 0x1fff);
    __bss_end = .;

    /* Deprecated */
    end = .;
}

/* Give an assert for a too huge binary. The maximum allowed size here is 8 MiB,
   minus the space for the stack and the initial low memory section.
   Notice the exact size doesn't matter much: we want to detect mistakes that
   would be much harder to find at runtime when no heap is available... */
ASSERT(end - 0x80000400 <= 8*1024*1024 - 64*1024 - 1024, "ERROR: the generated ELF is too big for N64 memory")
